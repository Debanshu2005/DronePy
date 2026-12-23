"""Durable fixed-membership consensus and authenticated DroneSwarm transport."""

import json
import random
import sqlite3
import time
from uuid import uuid4

from .peer_epoch import canonical, signature, verify
from .vendor import droneswarm, has_quorum, membership_view


class Replica:
    def __init__(self, node, epoch, path, send, clock=time.monotonic, wall=time.time, timeout=None):
        if node not in epoch.peers:
            raise ValueError("This peer is excluded from the epoch")
        self.node, self.epoch, self.send = node, epoch, send
        self.clock, self.wall = clock, wall
        self.clock_origin, self.wall_origin = clock(), wall()
        self.clock_failed = False
        self.timeout = timeout or (lambda: random.uniform(0.8, 1.5))
        self.owner = None
        if str(path) != ":memory:":
            self.owner = sqlite3.connect(f"{path}.owner", timeout=0)
            try:
                self.owner.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as exc:
                self.owner.close()
                raise ValueError("A peer process is already using this state journal") from exc
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS history (epoch TEXT PRIMARY KEY, body TEXT NOT NULL)")
        row = self.db.execute("SELECT body FROM journal WHERE id=1").fetchone()
        self.data = json.loads(row[0]) if row else None
        if self.data and self.data["node"] != node:
            self.close()
            raise ValueError("Durable state belongs to another peer")
        if self.data is None or self.data["epoch"] != epoch.id:
            if self.data and (epoch.generation != self.data["generation"] + 1 or not epoch.recovery
                              or epoch.recovery["previous_epoch"] != self.data["epoch"]):
                self.close()
                raise ValueError("Epoch does not extend this peer's durable journal")
            previous = self.data
            self.data = {"epoch": epoch.id, "generation": epoch.generation, "node": node, "term": 0,
                         "vote": None, "log": [], "commit": 0}
            with self.db:
                if previous:
                    self.db.execute("INSERT INTO history VALUES (?,?)", (previous["epoch"], canonical(previous).decode()))
                self.db.execute("INSERT OR REPLACE INTO journal VALUES (1, ?)", (canonical(self.data).decode(),))
        self.role, self.lead = "follower", None
        self.votes = set()
        self.next_index, self.matched, self.pending = {}, {}, {}
        self.reset_timer()
        self.next_send = 0
        self.on_report = lambda sender, body: None

    @property
    def term(self):
        return self.data["term"]

    @property
    def log(self):
        return self.data["log"]

    @property
    def commit(self):
        return self.data["commit"]

    @property
    def committed(self):
        return self.log[:self.commit]

    def persist(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO journal VALUES (1, ?)", (canonical(self.data).decode(),))

    def close(self):
        self.db.close()
        if self.owner is not None:
            self.owner.close()

    def live(self):
        if abs((self.wall() - self.wall_origin) - (self.clock() - self.clock_origin)) > 1:
            self.clock_failed = True
        return not self.clock_failed and self.epoch.live(self.wall())

    def reset_timer(self):
        self.deadline = self.clock() + self.timeout()

    def majority(self, voters):
        members = droneswarm("core.coordination.membership")
        view = membership_view({}, self.clock)
        view.nodes = {name: members.MemberNode(name, self.clock) for name in voters - {self.node}}
        return self.node in voters and has_quorum(self.node, self.epoch.peers, view)

    def emit(self, target, kind, **fields):
        self.send(target, {"term": self.term, "kind": kind, **fields})

    def broadcast(self, kind, **fields):
        for peer in self.epoch.peers:
            if peer != self.node:
                self.emit(peer, kind, **fields)

    def last_term(self, index):
        return self.log[index - 1]["term"] if index else 0

    def step_down(self, term, lead=None):
        if term > self.term:
            self.data.update(term=term, vote=None)
            self.persist()
        self.role, self.lead = "follower", lead
        self.reset_timer()

    def elect(self):
        self.role, self.lead = "candidate", None
        self.votes = {self.node}
        self.data.update(term=self.term + 1, vote=self.node)
        self.persist()
        self.reset_timer()
        self.broadcast("vote_request", index=len(self.log), last=self.last_term(len(self.log)))
        self.maybe_lead()

    def maybe_lead(self):
        if self.role != "candidate" or not self.majority(self.votes):
            return
        self.role = "leader"
        self.lead = self.node
        self.next_index = dict.fromkeys(self.epoch.peers, len(self.log) + 1)
        self.matched = dict.fromkeys(self.epoch.peers, 0)
        self.pending.clear()
        self.add_entry({"action": "noop"})

    def add_entry(self, command):
        if len(canonical(command)) > 12000:
            raise ValueError("Replicated command exceeds the UDP entry limit")
        self.log.append({"term": self.term, "command": command})
        self.persist()
        self.matched[self.node] = len(self.log)
        self.next_send = 0
        self.advance_commit()

    def propose(self, command):
        if not self.live() or self.role != "leader" or self.commit != len(self.log) or self.last_term(self.commit) != self.term:
            raise ValueError("The current lead has no available majority commitment")
        self.add_entry(command)
        return len(self.log)

    def advance_commit(self):
        for index in range(len(self.log), self.commit, -1):
            if self.last_term(index) == self.term and self.majority({peer for peer, matched in self.matched.items() if matched >= index}):
                self.data["commit"] = index
                self.persist()
                break

    def tick(self):
        if not self.live():
            return
        now = self.clock()
        if self.role == "leader" and now >= self.next_send:
            for peer in self.epoch.peers:
                if peer == self.node:
                    continue
                index = self.next_index[peer] - 1
                entry = self.log[index] if index < len(self.log) else None
                nonce = uuid4().hex
                self.pending[peer] = (nonce, index + (entry is not None))
                self.emit(peer, "append", index=index, last=self.last_term(index), entry=entry, commit=self.commit, nonce=nonce)
            self.next_send = now + 0.15
        elif self.role != "leader" and now >= self.deadline:
            self.elect()

    def receive(self, sender, message):
        if not self.live() or sender not in self.epoch.peers or sender == self.node:
            return
        kind, term = message["kind"], message["term"]
        if type(term) is not int or term < 0:
            return
        if kind == "report":
            if term == self.term:
                self.on_report(sender, message["body"])
            return
        if kind not in {"vote_request", "vote", "append", "ack"}:
            return
        if term > self.term:
            self.step_down(term)
        if kind == "vote_request":
            eligible = (term == self.term and self.data["vote"] in {None, sender}
                        and (message["last"], message["index"]) >= (self.last_term(len(self.log)), len(self.log)))
            if eligible:
                self.data["vote"] = sender
                self.persist()
                self.reset_timer()
            self.emit(sender, "vote", granted=eligible)
        elif kind == "vote" and term == self.term and self.role == "candidate" and message["granted"] is True:
            self.votes.add(sender)
            self.maybe_lead()
        elif kind == "append":
            self.append_remote(sender, message, term)
        elif kind == "ack" and term == self.term and self.role == "leader":
            expected = self.pending.get(sender)
            if not expected or expected[0] != message["nonce"]:
                return
            self.pending.pop(sender)
            if message["ok"] is True and message["index"] == expected[1]:
                self.matched[sender] = max(self.matched[sender], message["index"])
                self.next_index[sender] = self.matched[sender] + 1
                self.advance_commit()
            elif message["ok"] is False:
                self.next_index[sender] = max(1, self.next_index[sender] - 1)

    def append_remote(self, sender, message, term):
        index = message["index"]
        if term < self.term or type(index) is not int or not 0 <= index <= len(self.log) or self.last_term(index) != message["last"]:
            self.emit(sender, "ack", ok=False, index=0, nonce=message["nonce"])
            return
        self.step_down(term, sender)
        entry = message["entry"]
        if entry is not None:
            if index == len(self.log):
                self.log.append(entry)
            elif self.log[index] != entry:
                if index < self.commit:
                    return
                self.log[index:] = [entry]
            index += 1
        self.data["commit"] = max(self.commit, min(index, message["commit"]))
        self.persist()
        self.emit(sender, "ack", ok=True, index=index, nonce=message["nonce"])


class PeerNetwork:
    def __init__(self, node, epoch, secret, receive, wall=time.time):
        self.node, self.epoch, self.secret, self.receive, self.wall = node, epoch, secret, receive, wall
        if secret.public_key().public_bytes_raw() != epoch.keys[node].public_bytes_raw():
            raise ValueError("Private key does not match the epoch peer")
        peer = epoch.peers[node]
        self.protocol = droneswarm("shared.protocol.messages")
        serializer = droneswarm("shared.communication.serializers").JsonSerializer()
        self.adapter = droneswarm("shared.communication.network_node").UdpNetworkAdapter(
            node, peer["host"], peer["port"], "127.0.0.1", serializer,
        )
        self.adapter.net_secret = None  # Each message below uses the sender's own key.
        self.adapter.register_callback(self._receive)
        self.seen = {}

    async def send(self, target, message):
        peer = self.epoch.peers[target]
        body = {"epoch": self.epoch.id, "sender": self.node, "target": target, "time": self.wall(),
                "id": uuid4().hex, "message": message}
        packet = self.protocol.DiagnosticsMessage(sender_id=self.node, target_id=target, timestamp=self.wall(),
                                                  diagnostics={"body": body, "signature": signature(self.secret, body)})
        await self.adapter.send_to_address(peer["host"], peer["port"], packet)

    async def _receive(self, packet):
        if not isinstance(packet, self.protocol.DiagnosticsMessage) or packet.target_id != self.node:
            return
        try:
            body = packet.diagnostics["body"]
            sender = body["sender"]
            now = self.wall()
            if (sender != packet.sender_id or sender not in self.epoch.keys or body["epoch"] != self.epoch.id
                    or body["target"] != self.node or not abs(now - body["time"]) <= 5 or not self.epoch.live(now)):
                return
            verify(self.epoch.keys[sender], body, packet.diagnostics["signature"])
            self.seen = {key: expiry for key, expiry in self.seen.items() if expiry > now}
            key = (sender, body["id"])
            if key in self.seen:
                return
            self.seen[key] = now + 11
            self.receive(sender, body["message"])
        except (KeyError, ValueError, TypeError, OverflowError):
            return
