"""Local simulator fleet console. Each vehicle retains its individual safety gate."""

import argparse
import json
import time
from copy import deepcopy
from queue import Empty, Queue
from threading import Thread
from uuid import uuid4

from .flight.command_handler import DIRECT_COMMANDS, FlightRejected, FunctionCall, parse_function_calls, simulation_planner
from .flight.flight_manager import FlightManager, FlightSettings
from .swarm import (AssignmentError, HORIZONTAL_M, VERTICAL_M, Position, SurveyPlan, SwarmAuthority,
                    SwarmFlight, monitor_positions, routes_separated)


class Fleet:
    def __init__(self, adapters, settings, area_name, clock=time.monotonic, report=print):
        self.clock = clock
        self.report = report
        area = settings.areas.get(area_name)
        if area is None:
            raise FlightRejected(f"Unknown saved survey area: {area_name}")
        self.plan = SurveyPlan.split(area, adapters, settings.default_altitude_m)
        self.area_name = area_name
        self.authority = SwarmAuthority(self.plan, clock)
        self.workers = {}
        self.pending = {}
        for name, adapter in adapters.items():
            session = uuid4().hex
            payload = self.authority.connect(name, session)
            self.authority.acknowledge(name, session, payload)
            manager = FlightManager(adapter, deepcopy(settings), clock=clock,
                                    report=lambda text, name=name: report(f"{name}: {text}"))
            self.workers[name] = SwarmFlight(self.authority, manager, name, session)

    def tick(self):
        airborne = {}
        for name, worker in self.workers.items():
            controller = worker.manager.adapter
            controller.poll()
            t = controller.telemetry
            if (t.fresh(self.clock(), "heartbeat", "position", "gps", "ekf", "battery", "home")
                    and t.position_ok and t.home_confirmed and t.home is not None and t.gps_fix >= 3
                    and t.position is not None and t.battery_percent is not None and t.altitude_m is not None):
                position = Position(t.position, t.altitude_m)
                self.authority.heartbeat(name, worker.session, position, t.home, t.battery_percent)
                if t.armed or t.altitude_m > 0.5:
                    airborne[name] = position
        for left, right, horizontal, vertical, threat in monitor_positions(airborne):
            if horizontal < HORIZONTAL_M and vertical < VERTICAL_M:
                self.report(f"Separation breach {left}/{right}: {horizontal:.1f} m horizontal, {vertical:.1f} m vertical ({threat})")
                for name in (left, right):
                    worker = self.workers[name]
                    if worker.lease is not None:
                        self.authority.stop_active(worker.lease)
                        worker.lease = None
                        self._land(worker)
        for worker in self.workers.values():
            try:
                worker.tick()
            except (FlightRejected, AssignmentError) as exc:
                self.report(f"{worker.node}: {exc}")
                if worker.lease is not None:
                    self.authority.stop_active(worker.lease)
                    worker.lease = None
                    self._land(worker)

    def _land(self, worker):
        try:
            self.report(f"{worker.node}: {worker.manager.interrupt('land')}")
        except FlightRejected as exc:
            worker.manager.adapter.heartbeat_enabled = False
            self.report(f"{worker.node}: {exc}. Waiting for the simulator landing failsafe.")

    def allocate(self):
        leader = self.authority.refresh()
        if leader is None:
            raise AssignmentError("No majority lead is available")
        self.pending = {number: item for number, item in self.pending.items()
                        if self.authority.can_fly(item[0], activate=False)}
        proposals = []
        for lease in self.authority.assign(*leader, self.authority.term, flight_seconds=120):
            worker = self.workers[lease.worker]
            try:
                preview = worker.preview(lease)
            except FlightRejected as exc:
                self.authority.withdraw_unstarted(lease)
                self.report(f"{lease.worker} rejected {lease.strip}: {exc}")
                continue
            self.pending[lease.number] = (lease, preview)
            proposals.append((lease, preview))
        return proposals

    def confirm(self, number):
        if number not in self.pending:
            raise AssignmentError("No pending strip preview matches that number")
        lease, preview = self.pending.pop(number)
        self.workers[lease.worker].start(lease, preview)

    def survey(self, payload):
        if parse_function_calls(payload) != (FunctionCall("survey_area", self.area_name),):
            raise FlightRejected("The fleet can execute only the configured survey area")
        return self.allocate()

    def emergency(self, action):
        if action == "rtl":
            routes = []
            for worker in self.workers.values():
                controller = worker.manager.adapter
                if not controller.telemetry.armed and worker.lease is None:
                    continue
                if reason := worker.manager._rtl_problem():
                    raise FlightRejected(f"Cannot RTL {worker.node}: {reason}. Use land to request landing.")
                t = controller.telemetry
                routes.append((Position(t.position, t.altitude_m), Position(t.home, t.altitude_m), Position(t.home, 0)))
            if any(not routes_separated(first, second) for i, first in enumerate(routes) for second in routes[i+1:]):
                raise FlightRejected("Cannot RTL: fleet return paths overlap. Use land to request landing.")
        for lease, _ in self.pending.values():
            self.authority.withdraw_unstarted(lease)
        self.pending.clear()
        for name, worker in self.workers.items():
            if action == "rtl" and not worker.manager.adapter.telemetry.armed and worker.lease is None:
                continue
            if worker.lease is not None:
                self.authority.stop_active(worker.lease)
                worker.lease = None
            if action == "land":
                self._land(worker)
                continue
            try:
                self.report(f"{name}: {worker.manager.interrupt(action)}")
            except FlightRejected as exc:
                self.report(f"{name}: {exc}")


def console(fleet, detections=None, planner=None):
    inputs = Queue()
    results = Queue()
    generation = 0
    inference_pending = False

    def infer(text, request_id):
        try:
            results.put((request_id, planner(text), None))
        except (OSError, ValueError, KeyError) as exc:
            results.put((request_id, None, str(exc)))

    def show(proposals):
        for lease, preview in proposals:
            print(f"{lease.worker} will fly {lease.strip} on lease {lease.number}.")
            labels = {call.argument: f"the {lease.strip} {call.argument.rsplit(':', 1)[-1]}"
                      for call in preview.calls if call.name == "goto_place"}
            print(preview.describe(labels))
        print("Type confirm NUMBER to authorize a shown lease.")

    def receive():
        try:
            while True:
                text = input("dronepy-fleet> ").strip()
                inputs.put(text)
                if text.casefold() == "quit":
                    return
        except EOFError:
            inputs.put("quit")

    Thread(target=receive, daemon=True).start()
    print(f"Survey plan {fleet.plan.plan_id}. Commands: plan, allocate, confirm NUMBER, status, land, clear STRIP LEASE landed|left_area, quit")
    while True:
        fleet.tick()
        try:
            text = inputs.get(timeout=0.05)
        except Empty:
            if not results.empty():
                request_id, response, error = results.get_nowait()
                inference_pending = False
                if request_id == generation:
                    try:
                        if error:
                            raise FlightRejected(error)
                        show(fleet.survey(response))
                    except (ValueError, KeyError) as exc:
                        print(f"Rejected: {exc}")
            continue
        if not text:
            continue
        name, *args = text.split()
        name = name.casefold()
        try:
            if name == "quit":
                return
            if name in DIRECT_COMMANDS and not args:
                generation += 1
                fleet.emergency(DIRECT_COMMANDS[name])
            elif name == "plan" and not args:
                print(fleet.plan.serialize())
            elif name == "status" and not args:
                fleet.authority.refresh()
                print(json.dumps({key: record.state for key, record in fleet.authority.records.items()}))
            elif name == "allocate" and not args:
                show(fleet.allocate())
            elif name == "confirm" and len(args) == 1:
                fleet.confirm(int(args[0]))
            elif name == "clear" and len(args) == 3:
                fleet.authority.operator_clear(args[0], int(args[1]), args[2])
            elif name == "detections" and not args and detections is not None:
                print(detections.summary())
            elif planner is None:
                show(fleet.survey(simulation_planner(text)))
            elif not inference_pending:
                generation += 1
                inference_pending = True
                Thread(target=infer, args=(text, generation), daemon=True).start()
            else:
                print("Rejected: The planner is still processing a request")
        except (ValueError, KeyError) as exc:
            print(f"Rejected: {exc}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--airsim-port", type=int)
    backend.add_argument("--sitl", nargs="+", metavar="NAME=PORT")
    parser.add_argument("--vehicles", nargs="+")
    parser.add_argument("--places", required=True)
    parser.add_argument("--area", required=True)
    parser.add_argument("--detect", action="store_true", help="Share detections on the configured flat AirSim scene")
    parser.add_argument("--slm-port", type=int, help="Loopback llama.cpp server for natural-language survey requests")
    args = parser.parse_args()
    if args.detect and args.airsim_port is None:
        parser.error("--detect requires AirSim")
    if args.slm_port is not None and not 1024 <= args.slm_port <= 65535:
        parser.error("--slm-port must be between 1024 and 65535")
    settings = FlightSettings.load(args.places)
    if args.area not in settings.areas:
        parser.error(f"Unknown saved survey area: {args.area}")
    adapters, perception = {}, None
    try:
        if args.airsim_port is not None:
            if not args.vehicles or len(set(args.vehicles)) != len(args.vehicles):
                parser.error("--airsim-port requires unique --vehicles")
            from .flight.airsim_backend import AirSimSITL

            for name in args.vehicles:
                adapters[name] = AirSimSITL(args.airsim_port, name)
        else:
            from .flight.arducopter import ArduCopterSITL

            named_ports = dict(item.split("=", 1) for item in args.sitl)
            if len(named_ports) != len(args.sitl) or len({int(port) for port in named_ports.values()}) != len(args.sitl):
                parser.error("Every SITL vehicle needs a unique name and port")
            for name, port in named_ports.items():
                adapters[name] = ArduCopterSITL(int(port))
        fleet = Fleet(adapters, settings, args.area)
        if args.detect:
            from .sim_perception import FleetPerception

            perception = FleetPerception(args.airsim_port, {name: worker.session for name, worker in fleet.workers.items()})
        from .planner.function_calls import FunctionPlanner, LlamaServerCompletion

        planner = FunctionPlanner(LlamaServerCompletion(args.slm_port) if args.slm_port is not None else None,
                                  settings.places, settings.areas, settings.max_altitude_m, settings.aliases)
        console(fleet, perception, planner)
    except (OSError, ValueError, ImportError) as exc:
        parser.exit(1, f"Fleet: {exc}\n")
    finally:
        if perception is not None:
            perception.close()
        for adapter in adapters.values():
            adapter.close()


if __name__ == "__main__":
    main()
