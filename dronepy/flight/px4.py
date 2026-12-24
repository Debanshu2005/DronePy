"""Loopback PX4 SITL translator using the pinned DroneSwarm MAVSDK adapter."""

import asyncio
import math
import re
import select
import socket
import time
from concurrent.futures import TimeoutError
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread

from dronepy.vendor import droneswarm

from .arducopter import ArduCopterSITL
from .command_handler import FlightRejected
from .flight_manager import Telemetry


def _native_sample(response, fields):
    timestamp = re.search(r"^\s*timestamp:\s*(\d+)\s*\((\d+(?:\.\d+)?) seconds ago\)", response, re.MULTILINE)
    pattern = "|".join(fields)
    flags = re.findall(rf"^\s*({pattern}):\s*(True|False|0|1)\s*$", response, re.MULTILINE | re.IGNORECASE)
    if timestamp is None or len(flags) != len(fields) or len({name.casefold() for name, _ in flags}) != len(fields):
        return None
    sequence, age = int(timestamp[1]), float(timestamp[2])
    if sequence <= 0 or not 0 <= age < 3:
        return None
    return sequence, age, {name.casefold(): flag.casefold() in {"true", "1"} for name, flag in flags}


def native_fence_sample(response):
    sample = _native_sample(response, ("geofence_max_dist_triggered", "geofence_max_alt_triggered",
                                       "geofence_custom_fence_triggered"))
    if sample is not None:
        sequence, age, flags = sample
        return sequence, age, any(flags.values())


def native_position_sample(response):
    sample = _native_sample(response, ("lat_lon_valid", "alt_valid", "dead_reckoning"))
    if sample is not None:
        sequence, age, flags = sample
        return sequence, age, flags["lat_lon_valid"] and flags["alt_valid"] and not flags["dead_reckoning"]


class PX4Link:
    """Bind and observe the only simulator link used by MAVSDK."""

    def __init__(self, port, protocol):
        self.protocol = protocol
        self.telemetry = SimpleQueue()
        self.target = None
        self.fault = None
        self.heartbeats = True
        self.closed = Event()
        self.fc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sdk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.fc.bind(("127.0.0.1", port))
            self.sdk.bind(("127.0.0.1", 0))
        except BaseException:
            self.fc.close()
            self.sdk.close()
            raise
        self.address = f"udpout://127.0.0.1:{self.sdk.getsockname()[1]}"
        self.worker = Thread(target=self._relay, daemon=True)
        self.worker.start()

    def _from_controller(self, address, message):
        source = (address, message.get_srcSystem(), message.get_srcComponent())
        p = self.protocol
        if message.get_type() == "HEARTBEAT" and source[2] == p.MAV_COMP_ID_AUTOPILOT1:
            if message.autopilot != p.MAV_AUTOPILOT_INVALID:
                if message.autopilot != p.MAV_AUTOPILOT_PX4 or message.type != p.MAV_TYPE_QUADROTOR:
                    self.fault = "PX4 backend received a heartbeat from a different autopilot or vehicle type"
                elif self.target is not None and self.target != source:
                    self.fault = "PX4 SITL link received heartbeats from multiple flight controllers"
                elif address != ("127.0.0.1", 14580):
                    self.fault = "PX4 SITL requires the instance 0 loopback onboard link on source port 14580"
                else:
                    self.target = source
        return self.fault is None and source == self.target

    def _relay(self):
        parsers = {stream: self.protocol.MAVLink(None) for stream in (self.fc, self.sdk)}
        for parser in parsers.values():
            parser.robust_parsing = True
        sdk_address = None
        try:
            while not self.closed.is_set():
                ready, _, _ = select.select((self.fc, self.sdk), (), (), 0.1)
                for stream in ready:
                    packet, address = stream.recvfrom(65535)
                    for message in parsers[stream].parse_buffer(packet) or ():
                        kind = message.get_type()
                        if kind == "BAD_DATA":
                            continue
                        if stream == self.fc and self._from_controller(address, message):
                            self.telemetry.put((message, time.monotonic()))
                            if sdk_address is not None:
                                self.sdk.sendto(message.get_msgbuf(), sdk_address)
                        if stream == self.sdk:
                            if sdk_address is None:
                                sdk_address = address
                            if (sdk_address == address and self.target and self.fault is None
                                    and (kind != "HEARTBEAT" or self.heartbeats)):
                                self.fc.sendto(message.get_msgbuf(), self.target[0])
        except OSError as exc:
            if not self.closed.is_set():
                self.fault = f"PX4 simulator link failed: {exc}"

    def close(self):
        self.closed.set()
        self.worker.join(timeout=0.5)
        self.fc.close()
        self.sdk.close()


class PX4SITL:
    """Implement the shared Step contract with PX4 Action calls and verified limits."""

    INT_PARAMS = ("SYS_HITL", "SENS_EN_GPSSIM", "NAV_DLL_ACT", "COM_DLL_EXCEPT", "COM_DL_LOSS_T", "GF_ACTION",
                  "GF_SOURCE", "COM_LOW_BAT_ACT", "RTL_TYPE", "RTL_CONE_ANG")
    FLOAT_PARAMS = ("COM_FAIL_ACT_T", "GF_MAX_HOR_DIST", "GF_MAX_VER_DIST",
                    "BAT_LOW_THR", "BAT_CRIT_THR", "BAT_EMERGEN_THR", "RTL_RETURN_ALT", "RTL_LAND_DELAY",
                    "RTL_DESCEND_ALT", "RTL_MIN_DIST")
    AUTO_MODES = {1: "READY", 2: "TAKEOFF", 3: "LOITER", 5: "RTL", 6: "LAND"}
    GROUND_MODES = {1: "MANUAL", 3: "POSITION"}
    STREAMS = {"GLOBAL_POSITION_INT": 5, "GPS_RAW_INT": 4, "SYS_STATUS": 2, "HOME_POSITION": 2}

    def __init__(self, port, listener):
        from pymavlink.dialects.v20 import common as protocol

        if type(port) is not int or not 1024 <= port <= 65535:
            raise FlightRejected("Expected a loopback PX4 SITL UDP port")
        self._listener = Path(listener).absolute()
        if self._listener.name != "px4-listener" or not self._listener.is_file():
            raise FlightRejected("Select the local instance 0 SITL build's px4-listener executable")
        self.protocol = protocol
        self.telemetry = Telemetry()
        self.last_error = ""
        self.parameters = {}
        self._guided = False
        self._started_takeoff = False
        self._mode = None
        self._home_amsl = None
        self._takeoff_ack = None
        self._checked_failsafes = False
        self._native_reports = SimpleQueue()
        self._native_tasks = []
        self._loop = asyncio.new_event_loop()
        self._loop_worker = Thread(target=self._loop.run_forever, daemon=True)
        self._link = PX4Link(port, protocol)
        self._loop_worker.start()
        self._controller = None
        try:
            deadline = time.monotonic() + 8
            while not self._link.target and time.monotonic() < deadline:
                self.poll()
                time.sleep(0.025)
            self.poll()
            if not self._link.target:
                raise FlightRejected("No PX4 multicopter heartbeat on the loopback SITL link")
            self._call(self._connect(), 30)
        except BaseException:
            self.close()
            raise

    async def _connect(self):
        vendor = droneswarm("adapters.px4_adapter")
        if vendor.System is None:
            raise ImportError("PX4 SITL requires the mavsdk 3.x Python package")
        settings = droneswarm("shared.config.models").FlightConfig(
            adapter_type="px4", takeoff_altitude=5, max_velocity=1,
            px4_connection_string=self._link.address, airsim_host="", airsim_port=0,
        )
        self._controller = vendor.PX4FlightController("DronePy SITL", settings)
        with socket.socket() as test_port:
            test_port.bind(("127.0.0.1", 0))
            port = test_port.getsockname()[1]
        # Own this System directly. The upstream connection helper may terminate other SDK servers.
        self._controller.client = vendor.System(port=port, sysid=245, compid=190)
        await self._controller.client.connect(system_address=self._link.address)
        async for state in self._controller.client.core.connection_state():
            if state.is_connected:
                break
        client = self._controller.client
        for name in self.INT_PARAMS + self.FLOAT_PARAMS:
            getter = client.param.get_param_int if name in self.INT_PARAMS else client.param.get_param_float
            try:
                self.parameters[name] = await asyncio.wait_for(getter(name), timeout=1)
            except Exception:
                # Missing parameters are rejected by the typed failsafe gate below.
                continue
        if self.parameters.get("SYS_HITL") != 0 or self.parameters.get("SENS_EN_GPSSIM") != 1:
            raise FlightRejected("PX4 endpoint did not verify software simulation with simulated GPS and HIL disabled")
        self._controller._connected = True
        for name, hz in self.STREAMS.items():
            self._send_command(self.protocol.MAV_CMD_SET_MESSAGE_INTERVAL,
                               getattr(self.protocol, f"MAVLINK_MSG_ID_{name}"), 1_000_000 / hz, 0, 0, 0, 0, 0)
        self._native_tasks = [
            asyncio.create_task(self._observe_native("geofence_result", "fence", native_fence_sample)),
            asyncio.create_task(self._observe_native("vehicle_global_position", "ekf", native_position_sample)),
        ]

    async def _observe_native(self, topic, field, parse_sample):
        # PX4 v1.18 has no FENCE_STATUS stream and sets the MAVLink constant
        # position bit at rest, even with GNSS. Read the local SITL uORB topics.
        sequence = 0
        while True:
            process = None
            started = time.monotonic()
            try:
                process = await asyncio.create_subprocess_exec(
                    str(self._listener), topic, "-n", "1",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )
                output, _ = await asyncio.wait_for(process.communicate(), timeout=1.5)
                if process.returncode == 0:
                    sample = parse_sample(output.decode(errors="replace"))
                    if sample is not None and sample[0] > sequence:
                        sequence, age, value = sample
                        self._native_reports.put((field, started - age, value))
            except (OSError, TimeoutError):
                # Failed reads leave the previous sample to expire.
                pass
            finally:
                if process is not None and process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                    await process.communicate()
            await asyncio.sleep(0.5)

    def _send_command(self, command, *parameters):
        target_address, system, component = self._link.target
        encoder = self.protocol.MAVLink(None, srcSystem=245, srcComponent=191)
        message = self.protocol.MAVLink_command_long_message(system, component, command, 0, *parameters)
        if self._link.fault is None:
            self._link.fc.sendto(message.pack(encoder), target_address)

    def _call(self, coroutine, timeout):
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError as exc:
            future.cancel()
            raise FlightRejected("PX4 action or setup acknowledgement timed out") from exc

    @property
    def heartbeat_enabled(self):
        return self._link.heartbeats

    @heartbeat_enabled.setter
    def heartbeat_enabled(self, enabled):
        self._link.heartbeats = enabled

    def require_failsafes(self, settings):
        p = self.parameters
        expected = {"NAV_DLL_ACT": 3, "COM_DLL_EXCEPT": 0, "COM_FAIL_ACT_T": 0,
                    "GF_ACTION": 5, "GF_SOURCE": 0, "COM_LOW_BAT_ACT": 3,
                    "RTL_TYPE": 0, "RTL_LAND_DELAY": 0, "RTL_CONE_ANG": 0}
        errors = [f"{key}={value}" for key, value in expected.items() if p.get(key) != value]
        if not 2 <= p.get("COM_DL_LOSS_T", 0) <= 5:
            errors.append("COM_DL_LOSS_T between 2 and 5 seconds")
        if not 0 < p.get("BAT_EMERGEN_THR", 0) < p.get("BAT_CRIT_THR", 0) < p.get("BAT_LOW_THR", 0) < 1:
            errors.append("positive ordered low, critical and emergency battery thresholds")
        for name, limit in (("GF_MAX_HOR_DIST", settings.radius_m), ("GF_MAX_VER_DIST", settings.max_altitude_m)):
            if not math.isfinite(p.get(name, math.inf)) or p[name] <= limit:
                errors.append(f"{name} larger than the companion limit")
        if not 0 <= p.get("RTL_DESCEND_ALT", -1) <= p.get("RTL_RETURN_ALT", 0) <= settings.max_altitude_m:
            errors.append("home-relative return and descent altitudes inside the companion envelope")
        if not 2 <= p.get("RTL_RETURN_ALT", 0) or p.get("RTL_MIN_DIST") != 0:
            errors.append("RTL_RETURN_ALT at least 2 m and RTL_MIN_DIST=0")
        if errors:
            self._checked_failsafes = False
            raise FlightRejected("Unverified PX4 SITL failsafe settings: " + ", ".join(errors))
        self._checked_failsafes = True

    def poll(self):
        if self._link.fault:
            raise FlightRejected(self._link.fault)
        for _ in range(256):
            try:
                message, now = self._link.telemetry.get_nowait()
            except Empty:
                break
            self._receive(message, now)
        while True:
            try:
                field, now, value = self._native_reports.get_nowait()
            except Empty:
                break
            if field == "fence":
                self.telemetry.fence_breached = value
            else:
                self.telemetry.position_ok = value
            self.telemetry.received[field] = now

    def _receive(self, message, now):
        t, p = self.telemetry, self.protocol
        kind = message.get_type()
        if kind == "HEARTBEAT":
            armed = bool(message.base_mode & p.MAV_MODE_FLAG_SAFETY_ARMED)
            if armed != t.armed:
                t.home_confirmed = False
            t.armed = armed
            main, sub = (message.custom_mode >> 16) & 255, (message.custom_mode >> 24) & 255
            self._mode = self.AUTO_MODES.get(sub, "OTHER") if main == 4 else self.GROUND_MODES.get(main, "OTHER")
            self._refresh_mode()
            t.received["heartbeat"] = now
        elif kind == "GLOBAL_POSITION_INT":
            t.position = ArduCopterSITL._point(message.lat, message.lon)
            t.altitude_m = message.relative_alt / 1000
            t.received["position"] = now
            t.record_mavlink_heading(message.hdg, now)
        elif kind == "HOME_POSITION":
            t.home = ArduCopterSITL._point(message.latitude, message.longitude)
            t.home_confirmed = t.home is not None
            self._home_amsl = message.altitude / 1000 if t.home_confirmed else None
            t.received["home"] = now
        elif kind == "GPS_RAW_INT":
            t.gps_fix = message.fix_type
            t.received["gps"] = now
        elif kind == "SYS_STATUS":
            t.battery_percent = message.battery_remaining if 0 <= message.battery_remaining <= 100 else None
            t.received["battery"] = now
        elif (kind == "COMMAND_ACK" and message.command == p.MAV_CMD_NAV_TAKEOFF
              and message.target_system == 245 and message.target_component == 191):
            self._takeoff_ack = message.result

    def _refresh_mode(self):
        control_modes = {"TAKEOFF", "LOITER"} if self._started_takeoff else {"MANUAL", "POSITION", "READY", "LOITER"}
        if self._guided and self._mode in control_modes:
            self.telemetry.mode = "GUIDED"
        else:
            self.telemetry.mode = "BRAKE" if self._mode == "LOITER" else self._mode

    async def _perform(self, step):
        adapter = self._controller
        action = adapter.client.action
        if step.action == "arm":
            return await adapter.arm()
        if step.action == "goto":
            return await adapter.goto_location(step.point.latitude, step.point.longitude, step.altitude_m, math.nan)
        if step.action == "hold":
            return await adapter.hover()
        if step.action == "land":
            return await adapter.land()
        if step.action == "rtl":
            # Retain the verified RTL parameters. The vendored rtl() writes a new return altitude.
            await action.return_to_launch()
            return True
        return False

    def _takeoff(self, altitude):
        if (self._home_amsl is None or not self.telemetry.home_confirmed
                or not self.telemetry.fresh(time.monotonic(), "home", "heartbeat")):
            self.last_error = "PX4 takeoff requires a fresh home altitude"
            return False
        # MAVSDK Action takeoff uses the PX4 default. Send the confirmed altitude
        # in AMSL in the native NAV_TAKEOFF command, while retaining current XY.
        self._takeoff_ack = None
        sent_at = time.monotonic()
        self._send_command(self.protocol.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, math.nan, math.nan, math.nan,
                           self._home_amsl + altitude)
        deadline = sent_at + 4
        while time.monotonic() < deadline:
            self.poll()
            if self._takeoff_ack == self.protocol.MAV_RESULT_ACCEPTED:
                self._started_takeoff = True
                if self._mode in {"TAKEOFF", "LOITER"} and self.telemetry.received["heartbeat"] >= sent_at:
                    return True
            elif self._takeoff_ack not in {None, self.protocol.MAV_RESULT_IN_PROGRESS}:
                self.last_error = f"PX4 rejected NAV_TAKEOFF with result {self._takeoff_ack}"
                return False
            time.sleep(0.02)
        self.last_error = "PX4 takeoff did not receive an accepted ACK and TAKEOFF or HOLD heartbeat"
        return False

    def command(self, step):
        self.poll()
        self.last_error = ""
        if step.action not in {"hold", "land"} and not self._checked_failsafes:
            return False
        if step.action == "guided":
            # PX4 uses its native TAKEOFF and HOLD modes for Action navigation, not ArduPilot GUIDED.
            if self._mode != "LOITER" and not (not self.telemetry.armed and self._mode in {"READY", "MANUAL", "POSITION"}):
                return False
            self._guided = True
            self._started_takeoff = self.telemetry.armed
            self._refresh_mode()
            return True
        if step.action in {"hold", "rtl", "land"}:
            self._guided = False
            self._refresh_mode()
        try:
            if step.action == "takeoff":
                return self._takeoff(step.altitude_m)
            return bool(self._call(self._perform(step), 4))
        except Exception as exc:
            self.last_error = str(exc)
            return False

    def close(self):
        self.heartbeat_enabled = False
        if self._native_tasks:
            async def stop_observers():
                for task in self._native_tasks:
                    task.cancel()
                await asyncio.gather(*self._native_tasks, return_exceptions=True)

            self._call(stop_observers(), 3)
        if self._controller is not None:
            try:
                self._call(self._controller.disconnect(), 3)
            except (FlightRejected, OSError):
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._loop_worker.join(timeout=3)
        self._link.close()
        if not self._loop_worker.is_alive():
            self._loop.close()
