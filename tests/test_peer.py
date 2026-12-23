import asyncio
import json
import socket
import sys
import tempfile
import time
import unittest
from dataclasses import asdict
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dronepy.flight.flight_manager import FlightManager, FlightSettings
from dronepy.peer_consensus import PeerNetwork, Replica
from dronepy.peer_epoch import Epoch, certify, signature
from dronepy.peer_fleet import PeerFleet, digest
from dronepy.planner.function_calls import FunctionPlanner
from dronepy.swarm import SurveyPlan
from tests.test_flight_stage1 import MockAdapter


def keys_for(count):
    keys = {f"drone-{index}": Ed25519PrivateKey.generate() for index in range(count)}
    sockets = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in keys]
    try:
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        peers = {name: {"host": "127.0.0.1", "port": sock.getsockname()[1],
                        "key": key.public_key().public_bytes_raw().hex()}
                 for (name, key), sock in zip(keys.items(), sockets)}
    finally:
        for sock in sockets:
            sock.close()
    return keys, peers


class PeerSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_authentication_replay_epoch_and_intended_recipient(self):
        operator = Ed25519PrivateKey.generate()
        keys, peers = keys_for(2)
        epoch = Epoch(certify(operator, peers, 60, 100), operator.public_key())
        received = []
        network = PeerNetwork("drone-0", epoch, keys["drone-0"], lambda *args: received.append(args), lambda: 110)

        def packet(**overrides):
            body = {"epoch": epoch.id, "sender": "drone-1", "target": "drone-0", "time": 110, "id": "nonce",
                    "message": {"kind": "append", "term": 2}, **overrides}
            return network.protocol.DiagnosticsMessage(sender_id="drone-1", target_id="drone-0", timestamp=110,
                                                       diagnostics={"body": body, "signature": signature(keys["drone-1"], body)})

        invalid = packet()
        invalid.diagnostics["body"]["message"]["term"] = 3
        await network._receive(invalid)
        await network._receive(packet(epoch="previous"))
        await network._receive(packet(target="drone-2"))
        await network._receive(packet(time=100))
        self.assertEqual(received, [])
        await network._receive(packet())
        await network._receive(packet())
        self.assertEqual(received, [("drone-1", {"kind": "append", "term": 2})])

    async def test_single_worker_needs_operator_signature_and_committed_permit(self):
        op = Ed25519PrivateKey.generate()
        _, peers = keys_for(1)
        epoch = Epoch(certify(op, peers, 200, 100), op.public_key())
        adapter = MockAdapter()
        adapter.now = 10
        node = Replica("drone-0", epoch, ":memory:", lambda *_: None, lambda: adapter.now, lambda: 100 + adapter.now,
                       timeout=lambda: 0)
        try:
            settings = FlightSettings.load("places.sitl.example.json")
            fleet = PeerFleet(node, FlightManager(adapter, settings, lambda: adapter.now, lambda _: None),
                              FunctionPlanner(None, settings.places, settings.areas), op.public_key())
            fleet.tick()
            draft = fleet.propose_plan("survey practice field")
            fleet.pending_plan = draft
            fleet.tick()
            self.assertEqual(adapter.commands, [])
            with self.assertRaisesRegex(ValueError, "signature"):
                fleet.approve({"proposal": draft, "signature": "00"})
            signed = {"proposal": draft, "signature": signature(op, draft)}
            fleet.approve(signed)
            fleet.tick()  # assign and replicate
            self.assertEqual(adapter.commands, [])
            fleet.tick()  # consume the committed lease and local nonce
            self.assertTrue(adapter.commands)
            self.assertEqual(adapter.commands[0].action, "guided")
            lease = fleet.active
            original_term = node.term
            node.step_down(original_term + 1)
            self.assertFalse(fleet.valid(lease))
            adapter.now += 5
            fleet.tick()
            self.assertIsNone(fleet.active)
            self.assertEqual(adapter.commands[-1].action, "land")
            self.assertIn(lease["strip"], fleet.leases)
            with self.assertRaisesRegex(ValueError, "expired"):
                clearance = {"action": "clear", "epoch": epoch.id, "strip": lease["strip"],
                             "lease": lease["id"], "disposition": "landed"}
                fleet.approve({"proposal": clearance, "signature": signature(op, clearance)})
            adapter.now = lease["expires"] - 100 + 5
            node.tick()
            fleet.apply()
            self.assertIn(lease["strip"], fleet.leases)
            with self.assertRaisesRegex(ValueError, "signature"):
                fleet.approve({"proposal": clearance, "signature": "00"})
            fleet.approve({"proposal": clearance, "signature": signature(op, clearance)})
            fleet.apply()
            self.assertNotIn(lease["strip"], fleet.leases)
            self.assertNotIn(lease["strip"], fleet.done)
        finally:
            node.close()

    async def test_epoch_recovery_requires_wait_and_operator_physical_clearance(self):
        operator = Ed25519PrivateKey.generate()
        _, peers = keys_for(2)
        prior = Epoch(certify(operator, peers, 100, 100), operator.public_key())
        survivors = {"drone-0": peers["drone-0"]}
        fields = {"previous": prior, "confirmed": tuple(peers), "plan_digest": "aa" * 32, "unfinished": ["strip-2"]}
        with self.assertRaisesRegex(ValueError, "cutoff"):
            certify(operator, survivors, 100, 205, **fields)
        with self.assertRaisesRegex(ValueError, "Confirm all"):
            certify(operator, survivors, 100, 220, **{**fields, "confirmed": ()})
        current = Epoch(certify(operator, survivors, 100, 220, **fields), operator.public_key())
        self.assertFalse(prior.live(220))
        self.assertTrue(current.live(223))
        with self.assertRaisesRegex(ValueError, "excluded"):
            Replica("drone-1", current, ":memory:", lambda *_: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "peer.sqlite"
            Replica("drone-0", prior, path, lambda *_: None).close()
            Replica("drone-0", current, path, lambda *_: None).close()
            with self.assertRaisesRegex(ValueError, "durable"):
                Replica("drone-0", prior, path, lambda *_: None)

    async def test_recovery_reuses_only_operator_selected_unfinished_geometry(self):
        op = Ed25519PrivateKey.generate()
        _, peers = keys_for(2)
        prior = Epoch(certify(op, peers, 60, 100), op.public_key())
        settings = FlightSettings.load("places.sitl.example.json")
        plan = SurveyPlan.split(settings.areas["practice field"], prior.peers, settings.default_altitude_m)
        proposed = {"action": "plan", "epoch": prior.id, "area": "practice field", "plan": asdict(plan)}
        signed = {"proposal": proposed, "signature": signature(op, proposed)}
        successor = Epoch(certify(op, {"drone-0": peers["drone-0"]}, 100, 180, prior,
                                  confirmed=tuple(peers), plan_digest=digest(proposed), unfinished=["strip-2"]), op.public_key())
        adapter = MockAdapter()
        node = Replica("drone-0", successor, ":memory:", lambda *_: None, lambda: adapter.now, lambda: 180 + adapter.now,
                       timeout=lambda: 0)
        try:
            fleet = PeerFleet(node, FlightManager(adapter, settings, lambda: adapter.now, lambda _: None),
                              FunctionPlanner(None, settings.places, settings.areas), op.public_key())
            fleet.tick()
            with self.assertRaisesRegex(ValueError, "recovery|Only the current lead"):
                fleet.propose_plan("survey practice field")
            recovered = fleet.recover_plan(signed)
            self.assertEqual(tuple(recovered["plan"]["members"]), ("drone-0",))
            self.assertEqual(recovered["plan"]["strips"], (asdict(plan.strips[1]),))
            fleet.pending_plan = recovered
            fleet.approve({"proposal": recovered, "signature": signature(op, recovered)})
            fleet.tick()
            self.assertEqual(fleet.plan.strips, (plan.strips[1],))
        finally:
            node.close()


class PeerProcessTests(unittest.IsolatedAsyncioTestCase):
    async def output(self, process):
        while line := await asyncio.wait_for(process.stdout.readline(), 20):
            if line.startswith(b"RESULT "):
                return json.loads(line[7:])
        self.fail("UDP test peer exited")

    async def rpc(self, process, **message):
        process.stdin.write(json.dumps(message).encode() + b"\n")
        await process.stdin.drain()
        return await self.output(process)

    async def wait_for(self, peers, predicate):
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            status = dict(zip(peers, await asyncio.gather(*(self.rpc(process) for process in peers.values()))))
            if predicate(status):
                return status
            await asyncio.sleep(0.14)
        self.fail(f"UDP peers did not reach required state: {status}")

    async def scenario(self, count):
        operator = Ed25519PrivateKey.generate()
        secrets, addresses = keys_for(count)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            start = time.time() - 5
            (root / "epoch.json").write_text(json.dumps(certify(operator, addresses, 1800, start)), encoding="utf-8")
            (root / "operator.pub").write_text(operator.public_key().public_bytes_raw().hex(), encoding="ascii")
            processes = {}

            async def launch(node):
                proc = await asyncio.create_subprocess_exec(sys.executable, "-B", "-u", "-m", "tests.peer_worker", node, tmp,
                                                            stdout=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.STDOUT)
                processes[node] = proc
                self.assertEqual(await self.output(proc), "ready")

            try:
                for name, key in secrets.items():
                    (root / f"{name}.key").write_text(key.private_bytes_raw().hex(), encoding="ascii")
                for name in addresses:
                    await launch(name)
                def committed_leader(status):
                    return sum(row["role"] == "leader" and row["commit"] > 0 for row in status.values()) == 1
                statuses = await self.wait_for(processes, committed_leader)
                lead = next(name for name, s in statuses.items() if s["role"] == "leader" and s["commit"] > 0)
                await self.rpc(processes[lead], propose="approved-plan")
                await self.wait_for(processes, lambda states: all("approved-plan" in row["entries"] for row in states.values()))
                if count == 1:
                    print("PEER UDP 1: plan committed and replicated locally", flush=True)
                    return
                if count == 2:
                    follower = next(name for name in addresses if name != lead)
                    processes[follower].kill()
                    await processes[follower].wait()
                    await self.rpc(processes[lead], propose="no-majority")
                    await asyncio.sleep(1)
                    self.assertNotIn("no-majority", (await self.rpc(processes[lead]))["entries"])
                    print("PEER UDP 2: killing worker blocked new commitment", flush=True)
                    return
                other = [name for name in addresses if name != lead]
                partition = [{lead, other[0]}, set(other[1:])]
                for name, process in processes.items():
                    await self.rpc(process, allow=sorted(next(side for side in partition if name in side)))
                await self.rpc(processes[lead], propose="minority-work")
                await asyncio.sleep(2)
                for process in processes.values():
                    self.assertNotIn("minority-work", (await self.rpc(process))["entries"])
                processes[lead].kill()
                await processes[lead].wait()
                surviving = {name: processes[name] for name in other}
                for process in surviving.values():
                    await self.rpc(process, allow=other)
                statuses = await self.wait_for(surviving, committed_leader)
                elected = next(name for name, row in statuses.items() if row["role"] == "leader" and row["commit"] > 0)
                await self.wait_for(surviving, lambda states: states[elected]["entries"][-1] == "noop")
                await self.rpc(surviving[elected], propose="replacement")
                await self.wait_for(surviving, lambda states: all("replacement" in row["entries"] for row in states.values()))
                await launch(lead)
                for process in processes.values():
                    await self.rpc(process, allow=list(addresses))
                final = await self.wait_for(processes, lambda states: all("replacement" in row["entries"] for row in states.values()))
                self.assertTrue(all("approved-plan" in row["entries"] for row in final.values()))
                self.assertIn("error", await self.rpc(processes[lead], propose="stale-lead"))
                print("PEER UDP 4: partition blocked commits, lead killed, replacement committed and restarted peer caught up", flush=True)
            finally:
                for proc in processes.values():
                    if proc.returncode is None:
                        proc.kill()
                await asyncio.gather(*(proc.wait() for proc in processes.values()))

    async def test_real_loopback_with_one_two_and_four_processes(self):
        for count in (1, 2, 4):
            with self.subTest(count=count):
                await self.scenario(count)
