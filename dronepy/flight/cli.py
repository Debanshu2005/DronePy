"""Interactive user interface for the isolated Stage 1 SITL runtime."""

import json
from queue import Empty, Queue
from threading import Thread

from .command_handler import DIRECT_COMMANDS, CommandHandler, FlightRejected
from .flight_manager import FlightPlan, FlightManager, FlightSettings
from .simulator_config import SimulatorConfig


def run_sitl(port, places, first_instruction=None, slm_port=None):
    run_configured(SimulatorConfig("ardupilot", port, places, slm_port=slm_port), first_instruction)


def run_airsim(port, vehicle, places, first_instruction=None, slm_port=None):
    run_configured(SimulatorConfig("airsim", port, places, vehicle, slm_port), first_instruction)


def run_configured(connection, first_instruction=None):
    settings = FlightSettings.load(connection.places)
    run_simulator(connection.connect(), settings, first_instruction, connection.slm_port)


def run_simulator(adapter, settings, first_instruction=None, slm_port=None):
    manager = FlightManager(adapter, settings)
    handler = CommandHandler(manager)
    commands = Queue()
    results = Queue()
    generation = 0
    model_busy = False
    from ..planner.function_calls import FunctionPlanner, LlamaServerCompletion, calls_json

    planner = FunctionPlanner(LlamaServerCompletion(slm_port) if slm_port is not None else None,
                              settings.places, settings.areas, settings.max_altitude_m, settings.aliases)

    def infer(instruction, request_id):
        try:
            calls, source = planner.select(instruction, allow_unparsed_non_takeoff=True)
            results.put((request_id, json.dumps(calls_json(calls)), source, None))
        except (OSError, ValueError, KeyError) as exc:
            results.put((request_id, None, None, str(exc)))

    def show(result, source=None):
        if isinstance(result, FlightPlan):
            if source == "model":
                print("The model interpreted this request. Verify every action before confirming.")
            print(result.describe())
            print("Type confirm to execute this plan or decline to discard it.")
        else:
            print(result)

    def read_commands():
        try:
            while True:
                command = input("dronepy-sitl> ")
                commands.put(command)
                if command.strip().casefold() == "quit":
                    return
        except EOFError:
            commands.put(None)

    try:
        print("SITL ready. Commands include takeoff, go to NAME, survey NAME, move forward 3 m, stop, land and rtl.")
        if first_instruction is not None:
            commands.put(first_instruction)
        Thread(target=read_commands, daemon=True).start()
        while True:
            manager.tick()
            try:
                command = commands.get(timeout=0.05)
            except Empty:
                if not results.empty():
                    request_id, payload, source, error = results.get_nowait()
                    model_busy = False
                    if request_id == generation:
                        try:
                            if error:
                                raise FlightRejected(error)
                            show(handler.accept_planner_output(payload), source)
                        except FlightRejected as exc:
                            print(f"Rejected: {exc}")
                continue
            if command is None or command.strip().casefold() == "quit":
                break
            try:
                control = command.strip().casefold()
                if control == "confirm":
                    handler.confirm()
                elif control == "decline":
                    generation += 1
                    handler.decline()
                    print("Plan declined")
                elif control:
                    generation += 1
                    if planner is not None and control not in DIRECT_COMMANDS:
                        if model_busy:
                            raise FlightRejected("The planner is still processing a request")
                        handler.decline()
                        model_busy = True
                        Thread(target=infer, args=(command, generation), daemon=True).start()
                    else:
                        show(handler.submit(command))
            except FlightRejected as exc:
                print(f"Rejected: {exc}")
    finally:
        adapter.close()
