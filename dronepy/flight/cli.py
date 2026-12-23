"""Interactive user interface for the isolated Stage 1 SITL runtime."""

import json
from dataclasses import asdict
from queue import Empty, Queue
from threading import Thread

from .arducopter import ArduCopterSITL
from .command_handler import CommandHandler, FlightRejected
from .flight_manager import FlightPlan, FlightManager, FlightSettings


def run_sitl(port, places, first_instruction=None):
    settings = FlightSettings.load(places)
    run_simulator(ArduCopterSITL(port), settings, first_instruction)


def run_airsim(port, vehicle, places, first_instruction=None):
    from .airsim_backend import AirSimSITL

    settings = FlightSettings.load(places)
    run_simulator(AirSimSITL(port, vehicle), settings, first_instruction)


def run_simulator(adapter, settings, first_instruction=None):
    manager = FlightManager(adapter, settings)
    handler = CommandHandler(manager)
    commands = Queue()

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
        print("SITL ready. Commands include takeoff, go to NAME, survey NAME, stop, land and rtl.")
        if first_instruction is not None:
            commands.put(first_instruction)
        Thread(target=read_commands, daemon=True).start()
        while True:
            manager.tick()
            try:
                command = commands.get(timeout=0.05)
            except Empty:
                continue
            if command is None or command.strip().casefold() == "quit":
                break
            try:
                control = command.strip().casefold()
                if control == "confirm":
                    handler.confirm()
                elif control == "decline":
                    handler.decline()
                    print("Plan declined")
                elif control:
                    result = handler.submit(command)
                    if isinstance(result, FlightPlan):
                        print(json.dumps(asdict(result), indent=2))
                        print("Type confirm to execute this plan or decline to discard it.")
                    else:
                        print(result)
            except FlightRejected as exc:
                print(f"Rejected: {exc}")
    finally:
        adapter.close()
