"""SimpleFlight adapter with an independent landing watchdog."""

import json
import math
import subprocess
import sys
import time
from queue import Empty, Queue
from threading import Thread

from .command_handler import FlightRejected, unique_object
from .flight_manager import Point, Step, Telemetry


def local_client(port):
    import airsim

    return airsim.MultirotorClient(ip="127.0.0.1", port=port, timeout_value=1)


def require_simpleflight(client, vehicle):
    if vehicle not in client.listVehicles():
        raise FlightRejected(f"AirSim vehicle not found: {vehicle}")
    try:
        settings = json.loads(client.getSettingsString(), object_pairs_hook=unique_object)
        vehicle_type = settings["Vehicles"][vehicle]["VehicleType"]
        if settings["SimMode"].casefold() != "multirotor" or vehicle_type.casefold() != "simpleflight":
            raise FlightRejected(f"AirSim vehicle {vehicle} is not an explicitly configured SimpleFlight multicopter")
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise FlightRejected(f"Could not verify SimpleFlight identity for AirSim vehicle {vehicle}") from exc


class LandingWatchdog:
    def __init__(self, port, vehicle):
        self.process = subprocess.Popen(
            [sys.executable, "-B", "-m", "dronepy.flight.airsim_watchdog", str(port), vehicle],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        ready = Queue()
        Thread(target=lambda: ready.put(self.process.stdout.readline()), daemon=True).start()
        try:
            if ready.get(timeout=4).strip() != b"ready":
                self.close()
                raise FlightRejected("AirSim landing watchdog failed its connection check")
        except Empty as exc:
            self.close()
            raise FlightRejected("AirSim landing watchdog did not start") from exc

    @property
    def ready(self):
        return self.process.poll() is None and not self.process.stdin.closed

    def pulse(self, armed):
        self.process.stdin.write(b"1\n" if armed else b"0\n")
        self.process.stdin.flush()

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass


class AirSimSITL:
    def __init__(self, port, vehicle, *, client=None, watchdog=None, clock=time.monotonic):
        if type(port) is not int or not 1024 <= port <= 65535 or not vehicle:
            raise FlightRejected("Expected a named SimpleFlight vehicle and a loopback AirSim TCP port")
        self.client = client if client is not None else local_client(port)
        self.vehicle = vehicle
        require_simpleflight(self.client, vehicle)
        self.watchdog = watchdog if watchdog is not None else LandingWatchdog(port, vehicle)
        self.clock = clock
        self.telemetry = Telemetry(battery_percent=100.0, mode="LOITER")
        self.heartbeat_enabled = True
        self.last_error = ""
        self._next_poll = 0.0
        self._next_pulse = 0.0
        self._home_z = None
        self._battery_cost = 0.0
        self._previous_position = None
        self._source_timestamp = None
        self._pending_altitude = None
        self._ground_seen = False
        self._frame_origin = None
        self._returning = False

    def require_failsafes(self, settings):
        if not self.heartbeat_enabled or not self.watchdog.ready:
            raise FlightRejected("AirSim requires a running independent landing watchdog")
        self._battery_cost = settings.battery_percent_per_m

    def _pulse(self, armed):
        if self.heartbeat_enabled and self.watchdog.ready:
            self.watchdog.pulse(armed)

    def poll(self):
        now = self.clock()
        if now < self._next_poll:
            return
        self._next_poll = now + 0.2
        t = self.telemetry
        try:
            state = self.client.getMultirotorState(vehicle_name=self.vehicle)
            if not state.timestamp or state.timestamp == self._source_timestamp:
                return
            self._source_timestamp = state.timestamp
            gps = self.client.getGpsData(vehicle_name=self.vehicle)
            ground = state.landed_state == 0
            z = state.kinematics_estimated.position.z_val
            if not math.isfinite(z):
                return
            if self._home_z is None and ground and not t.armed:
                self._home_z = z
                self._ground_seen = True
            if self._home_z is None:
                return
            if t.mode in {"LAND", "RTL"} and ground and t.armed:
                self.client.armDisarm(False, vehicle_name=self.vehicle)
                t.armed = False
            t.altitude_m = self._home_z - z
            t.position = self._point(state.gps_location)
            t.heading_deg = self._heading(getattr(state.kinematics_estimated, "orientation", None))
            t.received["heading"] = now
            t.gps_fix = int(gps.gnss.fix_type) if gps.is_valid else 0
            t.position_ok = t.gps_fix >= 3 and t.position is not None
            t.home_confirmed = self._ground_seen and t.home is not None
            if t.position_ok and not t.armed and ground:
                if self._frame_origin is None:
                    self._frame_origin = self._point(self.client.getHomeGeoPoint(vehicle_name=self.vehicle))
                t.home = t.position
                t.home_confirmed = self._frame_origin is not None
                self._home_z = z
            if t.armed and self._previous_position is not None and t.position is not None:
                t.battery_percent = max(0.0, t.battery_percent - self._previous_position.distance(t.position) * self._battery_cost)
            self._previous_position = t.position
            t.received.update(dict.fromkeys(("heartbeat", "position", "gps", "ekf", "home", "battery", "fence"), now))
            if self._pending_altitude is not None and not ground and t.altitude_m >= 0.5:
                self.client.moveToZAsync(self._home_z - self._pending_altitude, 2, vehicle_name=self.vehicle)
                self._pending_altitude = None
            if self._returning and t.position_ok and t.position.distance(t.home) <= 1.5:
                self.command(Step("land"))
            if t.armed and self.heartbeat_enabled and not self.watchdog.ready:
                self.client.landAsync(vehicle_name=self.vehicle)
                self.heartbeat_enabled = False
            if now >= self._next_pulse:
                self._pulse(t.armed)
                self._next_pulse = now + 0.5
        except Exception as exc:
            self.last_error = str(exc)

    @staticmethod
    def _point(geo):
        if -90 <= geo.latitude <= 90 and -180 <= geo.longitude <= 180:
            return Point(geo.latitude, geo.longitude)
        return None

    @staticmethod
    def _heading(orientation):
        if orientation is None:
            return None
        x, y, z, w = (orientation.x_val, orientation.y_val, orientation.z_val, orientation.w_val)
        norm = x*x + y*y + z*z + w*w
        if not math.isfinite(norm) or not 0.9 <= norm <= 1.1:
            return None
        north = norm - 2 * (y*y + z*z)
        east = 2 * (w*z + x*y)
        if math.hypot(north, east) < 1e-6:
            return None
        return math.degrees(math.atan2(east, north)) % 360

    def command(self, step):
        from dronepy.vendor import droneswarm

        t = self.telemetry
        vehicle = {"vehicle_name": self.vehicle}
        try:
            if step.action == "guided":
                self.client.enableApiControl(True, **vehicle)
                t.mode = "GUIDED"
            elif step.action == "arm":
                if not self.watchdog.ready or not self.heartbeat_enabled:
                    return False
                self._pulse(True)
                if not self.client.armDisarm(True, **vehicle):
                    return False
                t.armed = True
            elif step.action == "takeoff":
                self.client.takeoffAsync(**vehicle)
                self._pending_altitude = step.altitude_m
            elif step.action in {"goto", "rtl"}:
                offsets = droneswarm("core.formation_manager").global_offset_local_m
                target = t.home if step.action == "rtl" else step.point
                altitude = t.altitude_m if step.action == "rtl" else step.altitude_m
                origin = self._frame_origin
                north, east = offsets(origin.latitude, origin.longitude, target.latitude, target.longitude)
                self.client.moveToPositionAsync(north, east, self._home_z - altitude, 2, **vehicle)
                self._pending_altitude = None
                if step.action == "rtl":
                    t.mode = "RTL"
            elif step.action == "hold":
                self._pending_altitude = None
                self.client.hoverAsync(**vehicle)
                t.mode = "BRAKE"
            elif step.action == "land":
                self._pending_altitude = None
                self.client.landAsync(**vehicle)
                t.mode = "LAND"
            else:
                return False
            self._returning = step.action == "rtl"
            return True
        except Exception as exc:
            self.last_error = str(exc)
            return False

    def close(self):
        self.heartbeat_enabled = False
        self.watchdog.close()
