"""Live simulator regression scenarios for the shared flight contract."""

import argparse
import asyncio
import json
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

from pymavlink import mavutil

from dronepy.flight.arducopter import ArduCopterSITL
from dronepy.flight.command_handler import CommandHandler, FlightRejected
from dronepy.flight.flight_manager import FlightManager, FlightSettings


ROOT = Path(__file__).resolve().parents[1]
PLACES = ROOT / "places.sitl.example.json"
PARAMETERS = Path(__file__).with_name("arducopter_stage1.parm")


def until(predicate, tick, description, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tick()
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(f"Timed out: {description}")


def ready(adapter):
    try:
        until(lambda: adapter.telemetry.home_confirmed and adapter.telemetry.position_ok
              and adapter.telemetry.gps_fix >= 3 and adapter.telemetry.battery_percent is not None
              and adapter.telemetry.fresh(time.monotonic(), "heartbeat", "gps", "position", "ekf", "battery", "home", "fence"),
              adapter.poll, "flight telemetry", 45)
    except AssertionError:
        print(f"TELEMETRY {adapter.telemetry}; PARAMETERS {adapter.parameters}", flush=True)
        raise


def takeoff(handler, adapter, altitude=5):
    ready(adapter)
    handler.submit(f"takeoff to {altitude} m")
    handler.confirm()
    def arrived():
        if handler.manager.recovery or not handler.manager.watching:
            raise AssertionError(f"Flight was interrupted during takeoff: {adapter.last_error}")
        return adapter.telemetry.armed and adapter.telemetry.altitude_m >= altitude - 0.7 and handler.manager.active is None
    until(arrived, handler.manager.tick, f"takeoff to {altitude} metres")


def ground(adapter):
    return adapter.telemetry.fresh(time.monotonic(), "heartbeat") and not adapter.telemetry.armed


def flight(adapter, handler):
    t = adapter.telemetry
    handler.submit("takeoff")
    handler.decline()
    until(lambda: True, handler.manager.tick, "decline")
    assert not t.armed
    print("PASS declined takeoff remains disarmed", flush=True)
    takeoff(handler, adapter)
    print(f"PASS confirmed takeoff at {t.altitude_m:.1f} m", flush=True)
    cfg = handler.manager.settings
    handler.submit("go to east marker")
    handler.confirm()
    until(lambda: handler.manager.active is None, handler.manager.tick, "arrival at saved place")
    assert t.position.distance(cfg.places["east marker"]) <= 1.5
    print(f"PASS saved-place arrival within {t.position.distance(cfg.places['east marker']):.1f} m", flush=True)
    pattern = handler.submit("survey practice field")
    handler.confirm()
    until(lambda: handler.manager.active is None, handler.manager.tick, "survey flight pattern", 90)
    assert t.position.distance(pattern.steps[-1].point) <= 1.5
    print(f"PASS survey flight pattern with {len(pattern.steps)} waypoints", flush=True)
    # Expire the app's cache after direct-command polling. The SITL still receives commands and ACKs.
    original_poll = adapter.poll
    original_receipts = t.received.copy()
    def stale_poll():
        original_poll()
        for key in t.received:
            t.received[key] -= 10
    adapter.poll = stale_poll
    assert handler.submit("stop") == "Flight controller accepted hold"
    assert handler.submit("land") == "Flight controller accepted land"
    adapter.poll = original_poll
    t.received.update(original_receipts)
    until(lambda: ground(adapter), handler.manager.tick, "disarm after LAND", 50)
    print("PASS direct STOP and LAND with stale companion telemetry", flush=True)
    takeoff(handler, adapter)
    original_poll = adapter.poll
    original_home_valid = t.home_confirmed
    def no_home_poll():
        original_poll()
        t.home_confirmed = False
    adapter.poll = no_home_poll
    try:
        handler.submit("rtl")
    except FlightRejected as exc:
        assert "home" in str(exc) and "Use land" in str(exc)
        print(f"PASS unsafe direct RTL rejected: {exc}", flush=True)
    else:
        raise AssertionError("Unsafe RTL was accepted")
    adapter.poll = original_poll
    t.home_confirmed = original_home_valid
    assert handler.submit("rtl") == "Flight controller accepted rtl"
    until(lambda: t.mode == "RTL", handler.manager.tick, "RTL mode")
    print("PASS direct RTL entered RTL with fresh GPS and home", flush=True)
    until(lambda: ground(adapter), handler.manager.tick, "disarm after RTL", 65)


def set_sim_parameter(adapter, name, value):
    # Test-only fault injection on the verified, private simulator connection.
    adapter._params.pop(name, None)
    adapter._connection.mav.param_set_send(*adapter._target, name.encode("ascii"), value,
                                           adapter.protocol.MAV_PARAM_TYPE_REAL32)
    until(lambda: adapter._params.get(name) == value, adapter.poll, f"set {name}", 5)


def telemetry_loss(adapter, handler):
    takeoff(handler, adapter)
    receive = adapter._receive
    adapter._receive = lambda message, now: None if message.get_type() == "GLOBAL_POSITION_INT" else receive(message, now)
    until(lambda: not adapter.heartbeat_enabled, handler.manager.tick, "heartbeat withdrawal after telemetry loss", 10)
    until(lambda: adapter.telemetry.mode == "LAND", handler.manager.tick, "native LAND on GCS loss", 12)
    print("PASS telemetry loss withdrew heartbeat and the controller entered LAND", flush=True)
    until(lambda: ground(adapter), handler.manager.tick, "disarm after telemetry-loss LAND", 45)


def relative_flight(adapter, handler):
    takeoff(handler, adapter)
    t = adapter.telemetry
    until(lambda: abs(t.altitude_m - 5) < 0.15 and t.heading_deg is not None,
          handler.manager.tick, "stable altitude and heading")
    for instruction in ("move right 4 m", "move up 3 m"):
        plan = handler.submit(instruction)
        print(plan.describe(), flush=True)
        handler.confirm()
        until(lambda: handler.manager.active is None, handler.manager.tick, instruction, 50)
        assert handler.manager.recovery is None
        step = plan.steps[-1]
        horizontal = t.position.distance(step.point)
        vertical = abs(t.altitude_m - step.altitude_m)
        assert horizontal <= 0.45 and vertical <= 0.3
        print(f"PASS {instruction}: horizontal error {horizontal:.2f} m, altitude error {vertical:.2f} m", flush=True)
    handler.submit("land")
    until(lambda: ground(adapter), handler.manager.tick, "disarm after relative movement", 50)


def native_fence(adapter, handler, set_parameter=set_sim_parameter, fence_parameter="FENCE_ALT_MAX"):
    takeoff(handler, adapter, altitude=13)
    set_parameter(adapter, fence_parameter, 10)
    until(lambda: adapter.telemetry.fence_breached, adapter.poll, "native fence breach", 15)
    until(lambda: adapter.telemetry.mode == "LAND", handler.manager.tick, "native fence LAND", 12)
    print("PASS geofence breach triggered native LAND", flush=True)
    until(lambda: ground(adapter), handler.manager.tick, "disarm after fence LAND", 45)


def low_battery(adapter, handler):
    takeoff(handler, adapter)
    # Keep voltage sag well away from the critical-LAND threshold while
    # exercising the independent native low-voltage RTL path.
    set_sim_parameter(adapter, "BATT_LOW_VOLT", 12)
    set_sim_parameter(adapter, "SIM_BATT_VOLTAGE", 11.625)
    until(lambda: adapter.telemetry.mode == "RTL", adapter.poll, "native low battery RTL", 20)
    print("PASS low simulated battery voltage triggered native RTL", flush=True)
    until(lambda: ground(adapter), adapter.poll, "disarm after battery RTL", 65)


def px4_parameter(adapter, name, value):
    # This helper is used only with the verified local SITL fixture.
    params = adapter._controller.client.param
    adapter._call(params.set_param_float(name, float(value)), 5)
    actual = adapter._call(params.get_param_float(name), 5)
    assert abs(actual - value) < 0.001, (name, actual, value)


def px4_low_battery(adapter, handler):
    takeoff(handler, adapter)
    params = adapter._controller.client.param
    names = ("SIM_BAT_MIN_PCT", "SIM_BAT_DRAIN")
    original = {name: adapter._call(params.get_param_float(name), 5) for name in names}
    try:
        # Discharge to 15 percent, between the critical RTL and emergency LAND thresholds.
        px4_parameter(adapter, "SIM_BAT_MIN_PCT", 15)
        px4_parameter(adapter, "SIM_BAT_DRAIN", 10)
        until(lambda: adapter.telemetry.mode == "RTL", adapter.poll, "native low battery RTL", 20)
        print("PASS simulated battery critical threshold triggered PX4 native RTL", flush=True)
        until(lambda: ground(adapter), adapter.poll, "disarm after battery RTL", 65)
    finally:
        for name, value in original.items():
            px4_parameter(adapter, name, value)


def crash_child(port, marker, px4_listener=None):
    if px4_listener is None:
        adapter = ArduCopterSITL(port)
    else:
        from dronepy.flight.px4 import PX4SITL

        adapter = PX4SITL(port, px4_listener)
    ready(adapter)
    handler = CommandHandler(FlightManager(adapter, FlightSettings.load(PLACES)))
    takeoff(handler, adapter)
    marker.touch()
    while True:
        handler.manager.tick()
        time.sleep(0.05)


def companion_crash(port, directory):
    marker = directory / "airborne"
    # Keep the Windows simulator's SERIAL0 socket open when the companion dies.
    # This relay forwards bytes while the companion is alive and sends no MAVLink
    # packets of its own. It decodes the still-live FC stream after the crash.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as simulator, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        relay_port = listener.getsockname()[1]
        args = [sys.executable, "-u", "-B", "-m", "tests.sitl_flight", "--child", str(relay_port), str(marker)]
        with subprocess.Popen(args, cwd=ROOT) as child:
            try:
                client, _ = listener.accept()
                with client:
                    _observe_crash(child, marker, simulator, client)
            finally:
                if child.poll() is None:
                    child.kill()


def _observe_crash(child, marker, simulator, client):
    decoder = mavutil.mavlink.MAVLink(None)
    decoder.robust_parsing = True
    current = None
    connected = True

    def observe():
        nonlocal current, connected
        peers = [simulator, client] if connected else [simulator]
        readable, _, _ = select.select(peers, [], [], 0.05)
        if client in readable:
            data = client.recv(8192)
            if data:
                simulator.sendall(data)
            else:
                connected = False
        if simulator in readable:
            data = simulator.recv(8192)
            if not data:
                raise AssertionError("SITL closed the relay connection")
            if connected:
                try:
                    client.sendall(data)
                except OSError:
                    connected = False
            for msg in decoder.parse_buffer(data) or ():
                if msg.get_type() == "HEARTBEAT":
                    current = msg

    until(lambda: marker.exists() or child.poll() is not None, observe, "companion child airborne", 65)
    assert marker.exists() and child.poll() is None
    assert current and current.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED
    child.kill()
    child.wait(5)
    connected = False
    until(lambda: current and mavutil.mode_string_v10(current) == "LAND",
          observe, "native LAND after companion crash", 15)
    print(f"PASS companion process killed (exit {child.returncode}); passive observer saw native LAND", flush=True)
    until(lambda: current and not current.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED,
          observe, "crash LAND disarm", 45)


def px4_companion_crash(port, listener, directory):
    marker = directory / "airborne"
    args = [sys.executable, "-u", "-B", "-m", "tests.sitl_flight", "--child", str(port), str(marker),
            "--px4-listener", str(listener)]
    with subprocess.Popen(args, cwd=ROOT) as child:
        status = {}

        def read():
            result = subprocess.run([str(listener.absolute()), "vehicle_status", "-n", "1"],
                                    capture_output=True, text=True, check=True, timeout=2)
            status.clear()
            status.update(re.findall(r"^\s*(arming_state|nav_state|failsafe|gcs_connection_lost):\s*(\w+)\s*$",
                                     result.stdout, re.MULTILINE))

        try:
            until(lambda: marker.exists() or child.poll() is not None, lambda: None, "PX4 companion child airborne", 65)
            assert marker.exists() and child.poll() is None
            read()
            assert status["arming_state"] == "2" and status["gcs_connection_lost"] == "False"
            child.kill()
            child.wait(5)
            # Read native status without opening a link or sending GCS traffic.
            until(lambda: status.get("nav_state") == "18" and status.get("failsafe") == "True"
                  and status.get("gcs_connection_lost") == "True", read, "PX4 native LAND after companion crash", 15)
            print(f"PASS PX4 companion killed (exit {child.returncode}); native LAND on GCS loss", flush=True)
            until(lambda: status.get("arming_state") == "1", read, "PX4 crash LAND disarm", 45)
        finally:
            if child.poll() is None:
                child.kill()


def cli_flight(port, slm_port=None, config=None):
    args = [sys.executable, "-u", "-B", "-m", "dronepy"]
    if config is None:
        args.extend(("--sitl-port", str(port), "--places", str(PLACES)))
    else:
        args.extend(("--flight-config", str(config)))
    if slm_port is not None:
        args.extend(("--slm-port", str(slm_port)))
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, cwd=ROOT) as cli:
        output = Queue()

        def read_output():
            for line in cli.stdout:
                output.put(line)
            output.put(None)

        def send(command):
            cli.stdin.write(command + "\n")
            cli.stdin.flush()

        def wait_for(*expected, timeout=60):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    line = output.get(timeout=0.25)
                except Empty:
                    continue
                if line is None:
                    raise AssertionError(f"CLI exited while waiting for {expected}")
                print(line, end="", flush=True)
                for word in expected:
                    if word in line:
                        return word
            raise AssertionError(f"CLI did not print {expected}")

        reader = Thread(target=read_output, daemon=True)
        reader.start()
        try:
            wait_for("SITL ready")
            for _ in range(30):
                send("Please launch to 6 m." if slm_port is not None else "takeoff")
                if wait_for("Type confirm", "Rejected:", timeout=30 if slm_port is not None else 5) == "Type confirm":
                    break
                time.sleep(2)
            else:
                raise AssertionError("The CLI never received complete flight telemetry")
            send("confirm")
            wait_for("Flight plan complete")
            send("land")
            wait_for("Flight controller accepted land")
            wait_for("Vehicle disarmed")
            send("quit")
            status = cli.wait(5)
            reader.join(2)
            if status:
                while not output.empty():
                    print(output.get() or "", end="", flush=True)
                raise AssertionError(f"CLI exited with status {status}")
            label = " with Q4_K_M function-call inference" if slm_port is not None else ""
            print(f"PASS python -m dronepy SITL CLI preview, confirm, takeoff, land and exit{label}", flush=True)
        finally:
            if cli.poll() is None:
                cli.kill()


async def tui_flight(port, screenshot):
    from tests.test_tui import see, submit
    from dronepy.flight.simulator_config import SimulatorConfig
    from dronepy.flight.tui_worker import Target
    from dronepy.tui import DroneTUI

    connection = SimulatorConfig("ardupilot", port, PLACES)
    ui = DroneTUI(Target("SITL", "ArduCopter", "Rules only", connection.connect,
                         FlightSettings.load(connection.places)), splash=False)
    async with ui.run_test(size=(80, 24)) as pilot:
        def ready_to_preview():
            t = ui.view.telemetry
            return (t is not None and t.home_confirmed and t.position_ok and t.gps_fix >= 3
                    and t.fresh(time.monotonic(), "heartbeat", "gps", "position", "ekf", "battery", "home", "fence"))

        await see(ready_to_preview, "fresh ArduCopter telemetry in Textual", timeout=65)
        await submit(ui, pilot, "Please Take Off to 5 m.")
        await see(lambda: ui.preview_token is not None, "Textual takeoff preview", timeout=10)
        assert not ui.view.telemetry.armed
        print("PASS Textual showed the original request and preview while ArduCopter remained disarmed", flush=True)
        if screenshot is not None:
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            with screenshot.open("x", encoding="utf-8") as output:
                output.write(ui.export_screenshot(title="DronePy | ArduCopter SITL"))
            print(f"Saved Textual screenshot: {screenshot}", flush=True)
        await pilot.press("ctrl+y")
        await see(lambda: ui.view.telemetry.armed and ui.view.telemetry.altitude_m >= 4.3 and not ui.view.current_step,
                  "confirmed takeoff complete", timeout=45)
        print(f"PASS Textual Ctrl+Y confirmed takeoff; ArduCopter reached {ui.view.telemetry.altitude_m:.1f} m", flush=True)
        await pilot.press("f3")
        await see(lambda: ui.view.telemetry.mode == "LAND", "Textual F3 entered LAND", timeout=15)
        await see(lambda: not ui.view.telemetry.armed, "ArduCopter landed and disarmed", timeout=45)
        print("PASS Textual F3 landed and disarmed ArduCopter", flush=True)
    ui.flight.thread.join(timeout=5)
    assert not ui.flight.thread.is_alive()
    print("PASS Textual session closed its controller connection", flush=True)


def run(binary, name, port, slm_port=None, screenshot=None):
    with tempfile.TemporaryDirectory(prefix="dronepy-sitl-") as temporary:
        directory = Path(temporary)
        log = directory / "arducopter.log"
        args = [str(binary), "--base-port", str(port), "--irlock-port", str(port + 5),
                "--model", "quad", "--home", "-35.363261,149.165230,584,0",
                "--defaults", str(PARAMETERS), "--serial0", f"tcp:{port}",
                "--serial1", f"tcp:{port + 1}"]
        with log.open("w", encoding="utf-8") as output, subprocess.Popen(args, cwd=directory, stdout=output,
                                                                         stderr=subprocess.STDOUT) as simulator:
            adapter = None
            try:
                time.sleep(2)
                if simulator.poll() is not None:
                    raise AssertionError(f"ArduCopter exited with code {simulator.returncode}")
                if name == "crash":
                    companion_crash(port, directory)
                elif name == "cli":
                    cli_flight(port, slm_port)
                elif name == "tui":
                    asyncio.run(tui_flight(port, screenshot))
                else:
                    adapter = ArduCopterSITL(port)
                    print(f"SITL {name}: connected on TCP {port}", flush=True)
                    ready(adapter)
                    handler = CommandHandler(FlightManager(adapter, FlightSettings.load(PLACES)))
                    adapter.require_failsafes(handler.manager.settings)
                    {"flight": flight, "telemetry": telemetry_loss, "fence": native_fence,
                     "battery": low_battery, "relative": relative_flight}[name](adapter, handler)
            except BaseException:
                if adapter is not None:
                    print(f"TELEMETRY {adapter.telemetry}; PARAMETERS {adapter.parameters}", flush=True)
                print(log.read_text(encoding="utf-8", errors="replace")[-6000:], flush=True)
                raise
            finally:
                if adapter is not None:
                    adapter.close()
                if simulator.poll() is None:
                    simulator.terminate()


def run_px4(port, listener, scenarios):
    from dronepy.flight.px4 import PX4SITL

    common = {"flight": flight, "telemetry": telemetry_loss, "battery": px4_low_battery, "relative": relative_flight}
    for scenario in scenarios:
        if scenario in {"crash", "cli"}:
            with tempfile.TemporaryDirectory(prefix="dronepy-px4-") as temporary:
                directory = Path(temporary)
                if scenario == "crash":
                    px4_companion_crash(port, listener, directory)
                else:
                    config = directory / "simulator.json"
                    config.write_text(json.dumps({"backend": "px4", "port": port, "places": str(PLACES),
                                                  "px4_listener": str(listener.absolute())}), encoding="utf-8")
                    cli_flight(port, config=config)
            continue
        adapter = PX4SITL(port, listener)
        try:
            print(f"PX4 SITL {scenario}: connected on UDP {port}", flush=True)
            ready(adapter)
            handler = CommandHandler(FlightManager(adapter, FlightSettings.load(PLACES)))
            adapter.require_failsafes(handler.manager.settings)
            if scenario == "fence":
                try:
                    native_fence(adapter, handler, px4_parameter, "GF_MAX_VER_DIST")
                finally:
                    px4_parameter(adapter, "GF_MAX_VER_DIST", adapter.parameters["GF_MAX_VER_DIST"])
            else:
                common[scenario](adapter, handler)
        finally:
            adapter.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--px4-port", type=int, help="Use an isolated, already running PX4 SITL instance")
    parser.add_argument("--px4-listener", type=Path, help="Path to the local PX4 SITL build's px4-listener")
    parser.add_argument("--child", nargs=2)
    parser.add_argument("--port", type=int, default=25763)
    parser.add_argument("--slm-port", type=int, help="Use the local model server for the CLI scenario")
    available = ("flight", "telemetry", "crash", "fence", "battery", "cli")
    parser.add_argument("--scenario", choices=(*available, "relative", "tui"), action="append")
    parser.add_argument("--screenshot", type=Path, help="Write a new SVG in the Textual SITL scenario")
    args = parser.parse_args()
    if args.child:
        crash_child(int(args.child[0]), Path(args.child[1]), args.px4_listener)
        return
    if args.px4_port is not None:
        if args.binary is not None or not args.scenario or args.px4_listener is None:
            parser.error("--px4-port requires --px4-listener and an explicit --scenario, and excludes --binary")
        run_px4(args.px4_port, args.px4_listener, args.scenario)
        return
    if args.binary is None:
        parser.error("--binary is required")
    scenarios = args.scenario or available
    for index, scenario in enumerate(scenarios):
        run(args.binary.resolve(), scenario, args.port + index * 10, args.slm_port, args.screenshot)


if __name__ == "__main__":
    main()
