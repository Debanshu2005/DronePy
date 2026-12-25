"""Interactive user interface for the isolated Stage 1 SITL runtime."""

from queue import Empty, Queue
from threading import Thread

from .command_handler import FlightRejected
from .flight_manager import FlightSettings
from .preview import PREVIEW_WARNING, request_line, write_web_preview
from .session import FlightSession
from .simulator_config import SimulatorConfig


def run_sitl(port, places, first_instruction=None, slm_port=None, *, web_preview_dir=None):
    run_configured(SimulatorConfig("ardupilot", port, places, slm_port=slm_port), first_instruction,
                   web_preview_dir=web_preview_dir)


def run_airsim(port, vehicle, places, first_instruction=None, slm_port=None, *, web_preview_dir=None):
    run_configured(SimulatorConfig("airsim", port, places, vehicle, slm_port), first_instruction,
                   web_preview_dir=web_preview_dir)


def run_configured(connection, first_instruction=None, *, web_preview_dir=None):
    settings = FlightSettings.load(connection.places)
    run_simulator(connection.connect(), settings, first_instruction, connection.slm_port,
                  web_preview_dir=web_preview_dir)


def run_simulator(adapter, settings, first_instruction=None, slm_port=None, *, web_preview_dir=None):
    session = FlightSession(adapter, settings, slm_port=slm_port)
    commands = Queue()

    def show(preview):
        if preview.source == "model":
            print("The model interpreted this request. Verify every action before confirming.")
        steps = preview.plan.describe()
        print(PREVIEW_WARNING)
        print(request_line(preview.instruction))
        print(steps)
        if web_preview_dir is not None:
            try:
                print(f"Web preview: {write_web_preview(web_preview_dir, preview.instruction, steps)}")
            except OSError as exc:
                print(f"Could not save web preview: {exc}")
        print("Type confirm to execute this plan or decline to discard it.")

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
            try:
                command = commands.get(timeout=0.05)
            except Empty:
                command = ""
            if command is None or command.strip().casefold() == "quit":
                break
            try:
                control = command.strip().casefold()
                if control == "confirm":
                    session.confirm(session.preview.token if session.preview else None)
                elif control == "decline":
                    session.cancel()
                elif control:
                    session.submit(command)
            except FlightRejected as exc:
                print(f"Rejected: {exc}")
            if preview := session.tick():
                show(preview)
    finally:
        adapter.close()
