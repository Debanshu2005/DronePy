"""Single-owner pymavlink connection to a local ArduCopter simulator."""

import math
import time

from .command_handler import FlightRejected
from .flight_manager import Point, Telemetry


class ArduCopterSITL:
    GCS_ID = 255
    STREAMS = {
        "SYS_STATUS": 2,
        "GPS_RAW_INT": 4,
        "GLOBAL_POSITION_INT": 5,
        "EKF_STATUS_REPORT": 4,
        "FENCE_STATUS": 2,
    }
    PARAMETERS = (
        "SYSID_MYGCS", "MAV_GCS_SYSID", "MAV_GCS_SYSID_HI", "FS_GCS_ENABLE", "FS_GCS_TIMEOUT", "FS_OPTIONS",
        "BATT_MONITOR", "BATT_FS_LOW_ACT", "BATT_FS_CRT_ACT", "BATT_LOW_TIMER", "BATT_LOW_VOLT", "BATT_CRT_VOLT",
        "FENCE_ENABLE", "FENCE_TYPE", "FENCE_ACTION", "FENCE_RADIUS", "FENCE_ALT_MAX", "FENCE_MARGIN", "FENCE_ALT_MAX_TP",
        "RTL_ALT", "RTL_ALT_M", "RTL_CLIMB_MIN", "RTL_CLIMB_MIN_M", "RTL_ALT_TYPE", "RTL_ALT_FINAL", "RTL_ALT_FINAL_M",
    )

    def __init__(self, port: int):
        from pymavlink import mavutil

        if type(port) is not int or not 1024 <= port <= 65535:
            raise FlightRejected("Expected a loopback SITL TCP port")
        self.mavutil = mavutil
        self.protocol = mavutil.mavlink
        self.telemetry = Telemetry()
        self.heartbeat_enabled = False
        self._next_heartbeat = 0.0
        self._next_home_request = 0.0
        self._target = None
        self._acks = {}
        self._params = {}
        self.last_error = ""
        self._status_text = ""
        self._connection = mavutil.mavlink_connection(
            f"tcp:127.0.0.1:{port}", source_system=self.GCS_ID, source_component=190, retries=0,
        )
        try:
            if not self._wait(lambda: self._target is not None, 5):
                raise FlightRejected("No ArduCopter heartbeat on the SITL connection")
            if not self._get_parameters(("SIM_SPEEDUP",), 2):
                raise FlightRejected("Endpoint did not identify itself as ArduPilot SITL")
            self.heartbeat_enabled = True
            self.parameters = self._get_parameters(self.PARAMETERS, 3)
            for name, rate in self.STREAMS.items():
                self._send(self.protocol.MAV_CMD_SET_MESSAGE_INTERVAL, getattr(self.protocol, f"MAVLINK_MSG_ID_{name}"),
                           1_000_000 / rate)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.heartbeat_enabled = False
        self._connection.close()

    def _wait(self, predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.poll()
            if predicate():
                return True
            time.sleep(0.025)
        return False

    def _get_parameters(self, names, timeout):
        for name in names:
            self._params.pop(name, None)
        # Pace reads to fit ArduPilot's parameter request queue. Older firmware
        # ignores the newer aliases, so absent replies cannot terminate the read.
        for start in range(0, len(names), 6):
            batch = names[start:start + 6]
            for name in batch:
                self._connection.mav.param_request_read_send(*self._target, name.encode("ascii"), -1)
            self._wait(lambda: all(name in self._params for name in batch), min(0.65, timeout))
        return {name: self._params[name] for name in names if name in self._params}

    def require_failsafes(self, settings):
        p = self.parameters
        expected = {
            "FS_GCS_ENABLE": 5, "FS_OPTIONS": 0, "BATT_MONITOR": 4, "BATT_FS_LOW_ACT": 2,
            "BATT_FS_CRT_ACT": 1, "FENCE_ENABLE": 1, "FENCE_TYPE": 3, "FENCE_ACTION": 2,
            "RTL_ALT_TYPE": 0,
        }
        errors = [f"{key}={value}" for key, value in expected.items() if p.get(key) != value]
        if p.get("MAV_GCS_SYSID", p.get("SYSID_MYGCS")) != self.GCS_ID or p.get("MAV_GCS_SYSID_HI", 0) not in (0, self.GCS_ID):
            errors.append("GCS system ID range restricted to 255")
        if not 2 <= p.get("FS_GCS_TIMEOUT", 0) <= 5:
            errors.append("FS_GCS_TIMEOUT between 2 and 5 seconds")
        if not 0 < p.get("BATT_CRT_VOLT", 0) < p.get("BATT_LOW_VOLT", 0) or not 0 < p.get("BATT_LOW_TIMER", 0) <= 10:
            errors.append("positive ordered voltage thresholds and BATT_LOW_TIMER of at most 10 seconds")
        margin = p.get("FENCE_MARGIN", 0)
        if (not math.isfinite(margin) or margin <= 0 or p.get("FENCE_RADIUS", 0) - margin < settings.radius_m
                or p.get("FENCE_ALT_MAX", 0) - margin < settings.max_altitude_m or p.get("FENCE_ALT_MAX_TP", 1) != 1):
            errors.append("home-relative controller fence enclosing the companion fence with margin")
        rtl_altitude = p.get("RTL_ALT_M", p.get("RTL_ALT", math.inf) / 100)
        if (not 2 <= rtl_altitude <= settings.max_altitude_m or p.get("RTL_CLIMB_MIN_M", p.get("RTL_CLIMB_MIN")) != 0
                or p.get("RTL_ALT_FINAL_M", p.get("RTL_ALT_FINAL")) != 0):
            errors.append("RTL altitude inside the envelope, zero minimum climb and final altitude zero")
        if errors:
            raise FlightRejected("Unverified SITL failsafe settings: " + ", ".join(errors))

    def poll(self):
        now = time.monotonic()
        if self.heartbeat_enabled and now >= self._next_heartbeat:
            self._connection.mav.heartbeat_send(self.protocol.MAV_TYPE_GCS, self.protocol.MAV_AUTOPILOT_INVALID,
                                                0, 0, self.protocol.MAV_STATE_ACTIVE)
            self._next_heartbeat = now + 0.5
        if self.heartbeat_enabled and self._target and now >= self._next_home_request:
            self._send(self.protocol.MAV_CMD_REQUEST_MESSAGE, self.protocol.MAVLINK_MSG_ID_HOME_POSITION)
            self._next_home_request = now + 1.0
        for _ in range(256):
            message = self._connection.recv_match(blocking=False)
            if message is None:
                break
            self._receive(message, time.monotonic())

    def _receive(self, message, now):
        kind = message.get_type()
        source = (message.get_srcSystem(), message.get_srcComponent())
        if (kind == "HEARTBEAT" and source[1] == self.protocol.MAV_COMP_ID_AUTOPILOT1
                and message.autopilot != self.protocol.MAV_AUTOPILOT_INVALID):
            if message.autopilot != self.protocol.MAV_AUTOPILOT_ARDUPILOTMEGA or message.type != self.protocol.MAV_TYPE_QUADROTOR:
                self.heartbeat_enabled = False
                raise FlightRejected("ArduPilot backend received a heartbeat from a different autopilot or vehicle type")
            if self._target is not None and source != self._target:
                self.heartbeat_enabled = False
                raise FlightRejected("ArduPilot SITL link received heartbeats from multiple flight controllers")
            self._target = source
        if self._target is None or source != self._target:
            return
        t = self.telemetry
        if kind == "HEARTBEAT":
            armed = bool(message.base_mode & self.protocol.MAV_MODE_FLAG_SAFETY_ARMED)
            if armed != t.armed:
                t.home_confirmed = False
            t.armed = armed
            t.mode = self.mavutil.mode_string_v10(message)
            t.received["heartbeat"] = now
        elif kind == "HOME_POSITION":
            t.home = self._point(message.latitude, message.longitude)
            t.home_confirmed = t.home is not None
            t.received["home"] = now
        elif kind == "GLOBAL_POSITION_INT":
            t.position = self._point(message.lat, message.lon)
            t.altitude_m = message.relative_alt / 1000
            t.received["position"] = now
            t.record_mavlink_heading(message.hdg, now)
        elif kind == "GPS_RAW_INT":
            t.gps_fix = message.fix_type
            t.received["gps"] = now
        elif kind == "EKF_STATUS_REPORT":
            valid = message.flags & self.protocol.EKF_POS_HORIZ_ABS
            t.position_ok = bool(valid and not message.flags & self.protocol.EKF_CONST_POS_MODE)
            t.received["ekf"] = now
        elif kind == "SYS_STATUS":
            t.battery_percent = message.battery_remaining if 0 <= message.battery_remaining <= 100 else None
            t.received["battery"] = now
        elif kind == "FENCE_STATUS":
            t.fence_breached = bool(message.breach_status)
            t.received["fence"] = now
        elif kind == "COMMAND_ACK":
            self._acks[message.command] = message.result
        elif kind == "STATUSTEXT":
            self._status_text = message.text.rstrip("\x00")
        elif kind == "PARAM_VALUE" and math.isfinite(message.param_value):
            self._params[message.param_id.rstrip("\x00")] = message.param_value

    @staticmethod
    def _point(latitude, longitude):
        if abs(latitude) <= 900_000_000 and abs(longitude) <= 1_800_000_000:
            return Point(latitude / 1e7, longitude / 1e7)
        return None

    def _send(self, command, *arguments):
        parameters = (*arguments, *((0.0,) * (7 - len(arguments))))
        self._connection.mav.command_long_send(*self._target, command, 0, *parameters)

    def command(self, step):
        p = self.protocol
        name = step.action
        self.last_error = ""
        self._status_text = ""
        modes = {"guided": "GUIDED", "hold": "BRAKE", "land": "LAND", "rtl": "RTL"}
        if name in modes:
            mode = self._connection.mode_mapping().get(modes[name])
            if mode is None:
                return False
            command, arguments = p.MAV_CMD_DO_SET_MODE, (p.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mode)
        elif name == "arm":
            command, arguments = p.MAV_CMD_COMPONENT_ARM_DISARM, (1,)
        elif name == "takeoff":
            command, arguments = p.MAV_CMD_NAV_TAKEOFF, (0, 0, 0, 0, 0, 0, step.altitude_m)
        elif name == "goto":
            command = p.MAV_CMD_DO_REPOSITION
        else:
            return False
        try:
            self._acks.pop(command, None)
            if name == "goto":
                self._connection.mav.command_int_send(
                    *self._target, p.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, command, 0, 0,
                    -1, 0, 0, math.nan, round(step.point.latitude * 1e7), round(step.point.longitude * 1e7),
                    step.altitude_m,
                )
            else:
                self._send(command, *arguments)
            self._wait(lambda: self._acks.get(command) not in (None, p.MAV_RESULT_IN_PROGRESS), 1.5)
            result = self._acks.get(command)
            if result == p.MAV_RESULT_ACCEPTED:
                return True
            if result is not None:
                label = p.enums["MAV_RESULT"].get(result)
                self.last_error = label.name if label is not None else f"MAV_RESULT {result}"
                if self._status_text:
                    self.last_error += f" ({self._status_text})"
            return False
        except OSError as exc:
            self.last_error = str(exc)
            return False
