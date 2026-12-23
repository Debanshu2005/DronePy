"""Run one simulator vehicle per authenticated peer process."""

import argparse
import asyncio
import hashlib
import json
import math
from dataclasses import asdict
from pathlib import Path
from threading import Thread
from uuid import uuid4

from .flight.command_handler import DIRECT_COMMANDS, FlightRejected, FunctionCall
from .flight.flight_manager import FlightManager, FlightSettings, Point
from .peer_consensus import PeerNetwork, Replica
from .peer_epoch import CLOCK_ALLOWANCE, Epoch, canonical, private_key, public_key, read_json, verify
from .planner.function_calls import FunctionPlanner, LlamaServerCompletion
from .swarm import (HORIZONTAL_M, VERTICAL_M, Position, Strip, SurveyPlan, monitor_positions,
                    recovery_envelopes_separated, strip_route)


FLIGHT_LEASE_S = 120
PERMIT_S = 4
FRESH_REPORT_S = 1.5
RECOVER_BEFORE_S = 10


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def unpack_plan(plan):
    strips = tuple(Strip(item["name"], Point(**item["entry"]), Point(**item["exit"]), item["altitude_m"])
                   for item in plan["strips"])
    if not strips or len({strip.name for strip in strips}) != len(strips):
        raise ValueError("Invalid approved strip names")
    return SurveyPlan(tuple(plan["members"]), strips)


class PeerFleet:
    def __init__(self, replica, manager, planner, operator_public):
        self.replica, self.manager, self.planner, self.operator = replica, manager, planner, operator_public
        self.session = uuid4().hex
        self.plan = None
        self.plan_approval = None
        self.pending_plan = None
        self.leases, self.permits, self.reports, self.nonces = {}, {}, {}, {}
        self.done = set()
        self.sent_done = None
        self.completed_landing_step = False
        self.active = None
        self.started = set()
        self.applied = 0
        self.next_report = 0
        self.replica.on_report = self.receive_report

    def propose_plan(self, instruction):
        if self.replica.role != "leader" or not self.replica.live() or self.plan is not None or self.replica.epoch.recovery:
            raise ValueError("Only the current lead can propose a new survey plan")
        term = self.replica.term
        calls, _ = self.planner.select(instruction)
        if self.replica.role != "leader" or self.replica.term != term:
            raise ValueError("Leadership changed while planning")
        if len(calls) != 1 or calls[0].name != "survey_area":
            raise FlightRejected("Peer mode requires exactly one named survey")
        area_name = calls[0].argument
        settings = self.manager.settings
        plan = SurveyPlan.split(settings.areas[area_name], self.replica.epoch.peers, settings.default_altitude_m)
        return {"action": "plan", "epoch": self.replica.epoch.id, "area": area_name, "plan": asdict(plan)}

    def recover_plan(self, previous):
        recovery = self.replica.epoch.recovery
        if self.replica.role != "leader" or self.plan is not None or recovery is None:
            raise ValueError("Only the recovery epoch's lead can resume the retained plan")
        payload = previous["proposal"]
        verify(self.operator, payload, previous["signature"])
        if (payload["epoch"] != recovery["previous_epoch"] or payload["action"] != "plan"
                or digest(payload) != recovery["plan_digest"]):
            raise ValueError("Recovery must use the previous approved plan")
        old = unpack_plan(payload["plan"])
        wanted = set(recovery["unfinished"])
        strips = tuple(strip for strip in old.strips if strip.name in wanted)
        if {strip.name for strip in strips} != wanted:
            raise ValueError("Recovery references a strip absent from the previous plan")
        plan = SurveyPlan(tuple(sorted(self.replica.epoch.peers)), strips)
        return {"action": "plan", "epoch": self.replica.epoch.id, "area": payload["area"],
                "plan": asdict(plan), "previous": previous}

    def approve(self, envelope):
        proposal = self.verify_approval(envelope)
        if proposal["action"] == "plan" and (self.plan is not None or digest(proposal) != digest(self.pending_plan)):
            raise ValueError("Approval must match the current displayed plan")
        if proposal["action"] == "clear":
            lease = self.leases.get(proposal["strip"])
            if (lease is None or proposal["lease"] != lease["id"] or self.replica.wall() < lease["expires"] + 2 * CLOCK_ALLOWANCE
                    or proposal["disposition"] not in {"landed", "left_area"}):
                raise ValueError("Clearance requires an expired matching lease and operator verification")
        return self.replica.propose({"action": proposal["action"], "approval": envelope})

    def verify_approval(self, envelope):
        proposal = envelope["proposal"]
        verify(self.operator, proposal, envelope["signature"])
        if proposal["epoch"] != self.replica.epoch.id or proposal["action"] not in {"plan", "clear"}:
            raise ValueError("Operator approval belongs to another epoch or action")
        return proposal

    def apply(self):
        while self.applied < self.replica.commit:
            entry = self.replica.log[self.applied]
            self.applied += 1
            event = entry["command"]
            action = event["action"]
            if action == "plan" and self.plan is None:
                payload = self.verify_approval(event["approval"])
                if self.replica.epoch.recovery:
                    recovery = self.replica.epoch.recovery
                    old = payload["previous"]["proposal"]
                    verify(self.operator, old, payload["previous"]["signature"])
                    old_strips = {strip["name"]: strip for strip in old["plan"]["strips"]}
                    approved = {strip["name"]: strip for strip in payload["plan"]["strips"]}
                    if (digest(old) != recovery["plan_digest"] or old["epoch"] != recovery["previous_epoch"]
                            or approved != {name: old_strips[name] for name in recovery["unfinished"]}):
                        raise ValueError("Recovered plan differs from the approved unfinished strips")
                self.plan = unpack_plan(payload["plan"])
                if set(self.plan.members) != set(self.replica.epoch.peers):
                    raise ValueError("Approved plan has different epoch membership")
                self.plan_approval = event["approval"]
            elif action == "lease" and self.plan is not None:
                self.leases[event["strip"]] = {**event, "term": entry["term"]}
                self.receive_permit(event, entry["term"])
            elif action == "permit":
                self.receive_permit(event, entry["term"])
            elif action == "done" and self.leases.get(event["strip"], {}).get("id") == event["id"]:
                self.done.add(event["strip"])
                self.leases.pop(event["strip"])
            elif action == "clear":
                payload = self.verify_approval(event["approval"])
                if self.leases.get(payload["strip"], {}).get("id") == payload["lease"]:
                    self.leases.pop(payload["strip"])

    def receive_permit(self, event, term):
        lease = self.leases.get(event["strip"])
        if (not lease or lease["id"] != event["id"] or lease["session"] != self.session
                or lease["worker"] != self.replica.node or term != lease["term"] or term != self.replica.term
                or self.plan is None or lease["plan"] != self.plan.plan_id):
            return
        since = self.nonces.pop(event["nonce"], -math.inf)
        now = self.replica.clock()
        if now - since < PERMIT_S:
            self.permits[lease["id"]] = since + PERMIT_S

    def receive_report(self, sender, report):
        if not isinstance(report, dict) or not isinstance(report.get("nonce"), str):
            return
        old = self.reports.get(sender)
        if old and old[0]["session"] == report["session"] and old[0]["sequence"] >= report["sequence"]:
            return
        self.reports[sender] = (report, self.replica.clock())

    def report(self):
        now = self.replica.clock()
        self.nonces = {nonce: t for nonce, t in self.nonces.items() if now - t < PERMIT_S}
        token = uuid4().hex
        self.nonces[token] = now
        t = self.manager.adapter.telemetry
        ready = (t.fresh(now, "heartbeat", "position", "gps", "ekf", "battery", "home", "fence") and t.position_ok
                 and t.home_confirmed and t.gps_fix >= 3 and t.position is not None and t.altitude_m is not None
                 and t.battery_percent is not None and 0 <= t.battery_percent <= 100)
        body = {"session": self.session, "sequence": now, "nonce": token, "ready": ready, "armed": t.armed,
                "position": asdict(Position(t.position, t.altitude_m)) if ready else None,
                "battery": t.battery_percent, "done": self.sent_done}
        self.receive_report(self.replica.node, body)
        self.replica.broadcast("report", body=body)

    @staticmethod
    def position(body):
        p = body["position"]
        return Position(Point(**p["point"]), p["altitude_m"])

    def schedule(self):
        r = self.replica
        if self.plan is None or r.role != "leader" or r.commit != len(r.log) or r.last_term(r.commit) != r.term:
            return
        now = r.wall()
        fresh = {name: body for name, (body, heard) in self.reports.items()
                 if r.clock() - heard < FRESH_REPORT_S and body["ready"]}
        for strip, lease in self.leases.items():
            body = fresh.get(lease["worker"])
            if not body or body["session"] != lease["session"]:
                continue
            if body["done"] == lease["id"] and not body["armed"] and now < lease["expires"]:
                r.propose({"action": "done", "strip": strip, "id": lease["id"]})
                return
            latest = next((e["command"]["nonce"] for e in reversed(r.committed)
                           if e["command"].get("id") == lease["id"] and "nonce" in e["command"]), None)
            if (lease["term"] == r.term and now < lease["expires"] - RECOVER_BEFORE_S and latest != body["nonce"]):
                # One renewal per second leaves capacity for other workers.
                last = next((e["command"].get("issued", 0) for e in reversed(r.committed)
                             if e["command"].get("id") == lease["id"]), 0)
                if now - last >= 0.85:
                    r.propose({"action": "permit", "strip": strip, "id": lease["id"], "nonce": body["nonce"], "issued": now})
                    return
        if r.epoch.end - now < 25:
            return
        busy = {lease["worker"] for lease in self.leases.values()}
        strips = {strip.name: strip for strip in self.plan.strips}
        reservations = [strip_route(Position(Point(**lease["launch"]), 0), strips[name]) for name, lease in self.leases.items()]
        for strip in self.plan.strips:
            if strip.name in self.done or strip.name in self.leases:
                continue
            bids = []
            for node, body in fresh.items():
                position = self.position(body)
                if node in busy or body["armed"] or abs(position.altitude_m) > 0.5:
                    continue
                route = strip_route(position, strip)
                cost = sum(a.point.distance(b.point) for a, b in zip(route, route[1:])) * self.manager.settings.battery_percent_per_m
                if body["battery"] >= self.manager.settings.battery_reserve_percent + cost and all(
                    recovery_envelopes_separated(route, old) for old in reservations
                ):
                    bids.append((cost + 100 - body["battery"], node, body, position))
            if bids:
                _, node, body, position = min(bids)
                r.propose({"action": "lease", "id": uuid4().hex, "strip": strip.name, "worker": node,
                           "session": body["session"], "nonce": body["nonce"], "issued": now,
                           "expires": min(now + FLIGHT_LEASE_S, r.epoch.end - CLOCK_ALLOWANCE),
                           "plan": self.plan.plan_id, "launch": asdict(position.point)})
                return

    def start(self, lease):
        strip = next(item for item in self.plan.strips if item.name == lease["strip"])
        prefix = f"{self.plan.plan_id[:12]}:{strip.name}"
        entry, exit = f"{prefix}:entry", f"{prefix}:exit"
        self.manager.settings.places.update({entry: strip.entry, exit: strip.exit})
        plan = self.manager.prepare((FunctionCall("takeoff", strip.altitude_m), FunctionCall("goto_place", entry),
                                     FunctionCall("goto_place", exit), FunctionCall("land")))
        if plan.home.distance(Point(**lease["launch"])) > 1 or not self.valid(lease):
            raise FlightRejected("Launch point moved outside its reserved corridor")
        self.started.add(lease["id"])
        self.active, self.sent_done = lease, None
        self.completed_landing_step = False
        self.manager.start(plan)

    def valid(self, lease):
        return (self.replica.live() and lease["term"] == self.replica.term
                and self.replica.wall() < lease["expires"] - RECOVER_BEFORE_S
                and self.replica.clock() < self.permits.get(lease["id"], 0))

    def stop(self):
        self.active = None
        try:
            self.manager.interrupt("land")
        except FlightRejected:
            self.manager.adapter.heartbeat_enabled = False

    def tick(self):
        r = self.replica
        self.apply()
        self.manager.adapter.poll()
        now = r.clock()
        if self.active and not self.valid(self.active):
            self.stop()
        if self.active:
            positions = {name: self.position(body) for name, (body, received) in self.reports.items()
                         if now - received < FRESH_REPORT_S and body["ready"] and body["armed"]}
            for left, right, horizontal, vertical, _ in monitor_positions(positions):
                if r.node in (left, right) and horizontal < HORIZONTAL_M and vertical < VERTICAL_M:
                    self.stop()
                    break
        if self.active and self.manager.active and self.manager.active.action == "land":
            self.completed_landing_step = True
        self.manager.tick()
        if self.active and self.completed_landing_step and not self.manager.active and not self.manager.watching:
            t = self.manager.adapter.telemetry
            strip = next(item for item in self.plan.strips if item.name == self.active["strip"])
            if (not t.armed and t.fresh(now, "heartbeat", "position") and t.position is not None
                    and t.position.distance(strip.exit) <= 2):
                self.sent_done = self.active["id"]
            self.active = None
        if not r.live():
            self.manager.adapter.heartbeat_enabled = False
            return
        if now >= self.next_report:
            self.next_report = now + 0.5
            self.report()
        if not self.active:
            for lease in self.leases.values():
                if (lease["worker"] == r.node and lease["session"] == self.session
                        and lease["id"] not in self.started and self.valid(lease)):
                    self.started.add(lease["id"])
                    try:
                        self.start(lease)
                    except FlightRejected as exc:
                        self.manager.report(f"Lease rejected: {exc}")
                    break
        self.schedule()
        r.tick()


async def run(args):
    operator = public_key(Path(args.operator_public).read_text(encoding="ascii").strip())
    epoch = Epoch(read_json(args.epoch), operator)
    key = private_key(args.peer_key)
    loop = asyncio.get_running_loop()
    jobs = set()

    def send(target, payload):
        task = loop.create_task(network.send(target, payload))
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    replica = Replica(args.node, epoch, args.state, send)
    adapter = None
    network = None
    try:
        if not replica.live():
            raise ValueError("The epoch is outside its authorized time window")
        network = PeerNetwork(args.node, epoch, key, replica.receive)
        settings = FlightSettings.load(args.places)
        if args.sitl_port:
            from .flight.arducopter import ArduCopterSITL
            adapter = ArduCopterSITL(args.sitl_port)
        else:
            from .flight.airsim_backend import AirSimSITL
            adapter = AirSimSITL(args.airsim_port, args.node)
        planner = FunctionPlanner(LlamaServerCompletion(args.slm_port) if args.slm_port else None,
                                  settings.places, settings.areas, settings.max_altitude_m, settings.aliases)
        fleet = PeerFleet(replica, FlightManager(adapter, settings), planner, operator)
        inputs = asyncio.Queue()

        def read_input():
            try:
                while True:
                    line = input("dronepy-peer> ").strip()
                    loop.call_soon_threadsafe(inputs.put_nowait, line)
                    if line.casefold() == "quit":
                        return
            except EOFError:
                loop.call_soon_threadsafe(inputs.put_nowait, "quit")

        await network.adapter.start()
        Thread(target=read_input, daemon=True).start()
        planning = None
        proposal_file = Path(args.state).with_suffix(".proposal.json")
        while True:
            fleet.tick()
            try:
                if planning and planning.done():
                    completed, planning = planning, None
                    pending = completed.result()
                    fleet.pending_plan = json.loads(canonical(pending))
                    proposal_file.write_text(json.dumps(fleet.pending_plan, indent=2), encoding="utf-8")
                    print(f"Survey {pending['area']}. Review the exact plan in {proposal_file}")
                    for strip in unpack_plan(pending["plan"]).strips:
                        print(f"Fly {strip.name} at {strip.altitude_m:g} metres for {strip.entry.distance(strip.exit):.1f} metres, then land.")
                command, _, argument = (await asyncio.wait_for(inputs.get(), timeout=0.03)).partition(" ")
                command = command.casefold()
                if command == "quit":
                    break
                if command in DIRECT_COMMANDS and not argument:
                    if not replica.live() and command != "land":
                        raise FlightRejected("Only landing is available outside the authorized epoch")
                    fleet.active = None
                    fleet.manager.interrupt(DIRECT_COMMANDS[command])
                elif command == "propose" and planning is None and replica.role == "leader":
                    planning = asyncio.create_task(asyncio.to_thread(fleet.propose_plan, argument))
                elif command == "recover" and planning is None and replica.role == "leader":
                    planning = asyncio.create_task(asyncio.to_thread(fleet.recover_plan, read_json(argument)))
                elif command == "confirm":
                    print(f"Submitted operator approval at log index {fleet.approve(read_json(argument))}")
                elif command == "clear" and replica.role == "leader":
                    strip, identifier, disposition = argument.split()
                    lease = fleet.leases.get(strip)
                    if (lease is None or identifier != lease["id"] or disposition not in {"landed", "left_area"}
                            or replica.wall() < lease["expires"] + 2 * CLOCK_ALLOWANCE):
                        raise ValueError("Clearance requires an expired lease and a landed or left_area disposition")
                    proposal = {"action": "clear", "epoch": epoch.id, "strip": strip,
                                "lease": identifier, "disposition": disposition}
                    path = Path(args.state).with_suffix(".clearance.json")
                    path.write_text(json.dumps(proposal, indent=2), encoding="utf-8")
                    print(f"Review and sign clearance for {strip} in {path}")
                elif command == "status":
                    unfinished = {strip.name: ("DONE" if strip.name in fleet.done else "UNRESOLVED"
                                  if strip.name in fleet.leases and replica.wall() >= fleet.leases[strip.name]["expires"]
                                  else "LEASED" if strip.name in fleet.leases else "READY")
                                  for strip in fleet.plan.strips} if fleet.plan else {}
                    print(json.dumps({"epoch": epoch.id, "term": replica.term, "leader": replica.lead,
                                      "committed": replica.commit, "plan": fleet.plan.plan_id if fleet.plan else None,
                                      "approval_digest": digest(fleet.plan_approval["proposal"]) if fleet.plan_approval else None,
                                      "strips": unfinished, "done": sorted(fleet.done), "leases": list(fleet.leases.values())}))
                elif command:
                    print("Rejected: unknown command or peer is not the lead")
            except TimeoutError:
                pass
            except (OSError, ValueError, KeyError) as exc:
                print(f"Rejected: {exc}")
    finally:
        if adapter is not None:
            adapter.close()
        if network is not None:
            await network.adapter.stop()
        replica.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("node", "epoch", "operator-public", "peer-key", "state", "places"):
        parser.add_argument(f"--{name}", required=True)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--sitl-port", type=int)
    backend.add_argument("--airsim-port", type=int)
    parser.add_argument("--slm-port", type=int)
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"Peer: {exc}\n")


if __name__ == "__main__":
    main()
