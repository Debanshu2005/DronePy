"""Resolve saved places, authorize a round trip and supervise its execution."""

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from .command_handler import RELATIVE_DIRECTIONS, RELATIVE_DISTANCE, FlightRejected, FunctionCall, RelativeMove, unique_object
from .backend import FlightBackend


def _number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise FlightRejected(f"Expected a number between {low} and {high}")
    return float(value)


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float

    @classmethod
    def from_json(cls, value):
        if not isinstance(value, list) or len(value) != 2:
            raise FlightRejected("Expected a [latitude, longitude] pair")
        return cls(_number(value[0], -80, 80), _number(value[1], -180, 180))

    def distance(self, other):
        lat1, lat2 = map(math.radians, (self.latitude, other.latitude))
        delta_lon = math.radians(other.longitude - self.longitude)
        a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
        return 12_742_000 * math.asin(math.sqrt(min(1.0, a)))

    def offset(self, bearing_deg, distance_m):
        lat, lon, bearing = map(math.radians, (self.latitude, self.longitude, bearing_deg))
        angle = distance_m / 6_371_000
        next_lat = math.asin(math.sin(lat) * math.cos(angle) + math.cos(lat) * math.sin(angle) * math.cos(bearing))
        next_lon = lon + math.atan2(math.sin(bearing) * math.sin(angle) * math.cos(lat),
                                    math.cos(angle) - math.sin(lat) * math.sin(next_lat))
        return Point(math.degrees(next_lat), (math.degrees(next_lon) + 180) % 360 - 180)


@dataclass(frozen=True)
class Area:
    southwest: Point
    northeast: Point
    spacing_m: float

    def route(self):
        south, west = self.southwest.latitude, self.southwest.longitude
        north, east = self.northeast.latitude, self.northeast.longitude
        if not 0 < north - south < 0.02 or not 0 < east - west < 0.02:
            raise FlightRejected("Survey requires an ordered local rectangle")
        strips = math.ceil(self.southwest.distance(Point(north, west)) / self.spacing_m)
        if strips > 32:
            raise FlightRejected("Survey area requires more than 32 strips")
        points = []
        for index in range(strips):
            latitude = south + (north - south) * (index + 0.5) / strips
            edges = (west, east) if index % 2 == 0 else (east, west)
            points.extend(Point(latitude, longitude) for longitude in edges)
        return points


@dataclass(frozen=True)
class FlightSettings:
    radius_m: float
    max_altitude_m: float
    default_altitude_m: float
    battery_reserve_percent: float
    battery_percent_per_m: float
    takeoff_landing_percent: float
    places: dict[str, Point]
    areas: dict[str, Area]
    aliases: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path):
        try:
            config = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
            fence = config["geofence"]
            battery = config["battery"]
            aliases = config.get("aliases", {})
            if type(aliases) is not dict or aliases.keys() - {"places", "areas"}:
                raise FlightRejected("Aliases must be grouped by places and areas")
            for group, names in aliases.items():
                if type(names) is not dict:
                    raise FlightRejected("Expected alias-to-name mappings")
                for alias, name in names.items():
                    if not alias.strip() or alias != alias.strip() or not isinstance(name, str) or name not in config[group]:
                        raise FlightRejected(f"Invalid saved {group} alias: {alias}")
            max_altitude = _number(fence["max_altitude_m"], 4, 120)
            return cls(
                _number(fence["radius_m"], 10, 1000),
                max_altitude,
                _number(config["default_altitude_m"], 2, max_altitude),
                _number(battery["reserve_percent"], 5, 90),
                _number(battery["percent_per_m"], 0.001, 10),
                _number(battery["takeoff_landing_percent"], 1, 50),
                {name: Point.from_json(point) for name, point in config["places"].items()},
                {
                    name: Area(
                        Point.from_json(area["southwest"]), Point.from_json(area["northeast"]),
                        _number(area["strip_spacing_m"], 2, 100),
                    )
                    for name, area in config["areas"].items()
                },
                aliases,
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise FlightRejected(f"Invalid saved-places file: {exc}") from exc


@dataclass
class Telemetry:
    position: Point | None = None
    home: Point | None = None
    altitude_m: float | None = None
    battery_percent: float | None = None
    gps_fix: int = 0
    position_ok: bool = False
    home_confirmed: bool = False
    armed: bool = False
    mode: str = "UNKNOWN"
    fence_breached: bool = False
    received: dict[str, float] = field(default_factory=dict)
    heading_deg: float | None = None

    def fresh(self, now, *fields):
        return all(0 <= now - self.received.get(name, -math.inf) <= 3.0 for name in fields)

    def record_mavlink_heading(self, centidegrees, now):
        self.heading_deg = centidegrees / 100 if 0 <= centidegrees < 36_000 else None
        self.received["heading"] = now


@dataclass(frozen=True)
class RelativeOrigin:
    point: Point
    altitude_m: float
    heading_deg: float

    @classmethod
    def from_telemetry(cls, telemetry, now):
        heading = telemetry.heading_deg
        if heading is None or not 0 <= heading < 360 or not telemetry.fresh(now, "heading"):
            raise FlightRejected("Relative movement requires a fresh vehicle heading")
        return cls(telemetry.position, telemetry.altitude_m, heading)

    def verify(self, current):
        turn = abs((current.heading_deg - self.heading_deg + 180) % 360 - 180)
        if self.point.distance(current.point) > 0.35 or abs(current.altitude_m - self.altitude_m) > 0.25 or turn > 5:
            raise FlightRejected("Vehicle moved or turned since the relative preview. Request a new preview.")


@dataclass(frozen=True)
class Step:
    action: str
    point: Point | None = None
    altitude_m: float | None = None
    relative_origin: RelativeOrigin | None = None


@dataclass(frozen=True)
class FlightPlan:
    calls: tuple[FunctionCall, ...]
    steps: tuple[Step, ...]
    home: Point
    distance_m: float
    battery_required_percent: float

    def describe(self, labels=None):
        takeoff_altitude = next((step.altitude_m for step in self.steps if step.action == "takeoff"), None)
        cruise_altitude = next((step.altitude_m for step in self.steps if step.action == "goto"), None)
        actions = {
            "takeoff": f"Take off to {takeoff_altitude or 0:g} metres above home.",
            "goto_place": f"Fly to {{name}} at {cruise_altitude or 0:g} metres above home.",
            "survey_area": f"Fly a survey pattern over {{name}} at {cruise_altitude or 0:g} metres above home.",
            "hold": "Hold the vehicle in place.",
            "rtl": "Return to the launch point.",
            "land": "Land at the current location.",
        }
        names = labels or {}
        lines = []
        for number, call in enumerate(self.calls, 1):
            if call.name == "move_relative":
                move = call.argument
                description = f"Move {move.direction} {move.distance_m:g} metres from the current heading and position."
            else:
                description = actions[call.name].format(name=names.get(call.argument, repr(call.argument)))
            lines.append(f"{number}. {description}")
        lines.append(f"Safety estimate including return to home is {self.distance_m:.1f} metres "
                     f"and requires at least {self.battery_required_percent:.1f}% battery.")
        return "\n".join(lines)


class FlightManager:
    def __init__(self, adapter: FlightBackend, settings, clock=time.monotonic, report=print):
        self.adapter = adapter
        self.settings = settings
        self.clock = clock
        self.report = report
        self.remaining = []
        self.active = None
        self.deadline = 0.0
        self.watching = False
        self.recovery = None
        self.approved_home = None

    def prepare(self, calls, *, relative_origin=None):
        if self.recovery or self.active or self.remaining:
            raise FlightRejected("A flight or recovery is already in progress")
        self.adapter.poll()
        t = self._validate_safety_gate()
        self.adapter.require_failsafes(self.settings)
        steps = []
        altitude = self.settings.default_altitude_m
        airborne = t.armed and t.altitude_m > 1.0
        # ArduCopter establishes home at the launch point on arming.
        planned_home = t.home if t.armed else t.position
        if t.armed and (not airborne or t.mode not in {"GUIDED", "BRAKE", "LOITER"}):
            raise FlightRejected("Vehicle is armed in a state that cannot start a new flight plan")
        if airborne and t.mode != "GUIDED" and calls[0].name in {"goto_place", "survey_area", "move_relative"}:
            steps.append(Step("guided"))
        for index, call in enumerate(calls):
            if call.name == "takeoff":
                if index != 0 or t.armed:
                    raise FlightRejected("Takeoff must be first and requires a disarmed vehicle")
                altitude = float(call.argument) if call.argument is not None else self.settings.default_altitude_m
                if not 2 <= altitude <= self.settings.max_altitude_m:
                    raise FlightRejected("Takeoff altitude is outside configured limits")
                steps.extend((Step("guided"), Step("arm"), Step("takeoff", altitude_m=altitude)))
                airborne = True
            elif not airborne:
                raise FlightRejected(f"{call.name} requires an airborne vehicle")
            elif call.name == "move_relative":
                if index != 0 or any(item.name not in {"hold", "land", "rtl"} for item in calls[1:]):
                    raise FlightRejected("Preview relative movement separately from other navigation")
                current = RelativeOrigin.from_telemetry(t, self.clock())
                origin = relative_origin or current
                origin.verify(current)
                steps.append(self._relative_step(call.argument, origin))
            elif call.name == "goto_place":
                point = self.settings.places.get(call.argument)
                if point is None:
                    raise FlightRejected(f"Unknown saved place: {call.argument}")
                steps.append(Step("goto", point, altitude))
            elif call.name == "survey_area":
                area = self.settings.areas.get(call.argument)
                if area is None:
                    raise FlightRejected(f"Unknown saved area: {call.argument}")
                corners = (area.southwest, area.northeast,
                           Point(area.southwest.latitude, area.northeast.longitude),
                           Point(area.northeast.latitude, area.southwest.longitude))
                if any(planned_home.distance(point) > self.settings.radius_m for point in corners):
                    raise FlightRejected("Survey area extends outside the geofence")
                steps.extend(Step("goto", point, altitude) for point in area.route())
            else:
                if index != len(calls) - 1:
                    raise FlightRejected(f"{call.name} must be the last function")
                steps.append(Step(call.name))
        points = [t.position, *(step.point for step in steps if step.point is not None), planned_home]
        if any(planned_home.distance(point) > self.settings.radius_m for point in points):
            raise FlightRejected("Flight route extends outside the geofence")
        if any(abs(a.longitude - b.longitude) >= 180 for a, b in zip(points, points[1:])):
            raise FlightRejected("Flight route crosses the antimeridian")
        distance = self._route_distance(points, steps)
        required = self._battery_required(distance)
        if t.battery_percent < required:
            raise FlightRejected(f"Round trip needs {required:.1f}% battery including reserve")
        return FlightPlan(calls, tuple(steps), planned_home, distance, required)

    def _relative_step(self, move, origin):
        if not isinstance(move, RelativeMove) or move.direction not in RELATIVE_DIRECTIONS:
            raise FlightRejected("Invalid relative direction")
        distance = _number(move.distance_m, RELATIVE_DISTANCE["minimum"], RELATIVE_DISTANCE["maximum"])
        bearing = {"forward": 0, "right": 90, "backward": 180, "left": -90}.get(move.direction)
        point = origin.point if bearing is None else origin.point.offset(origin.heading_deg + bearing, distance)
        altitude = origin.altitude_m
        if move.direction == "up":
            altitude += distance
        elif move.direction == "down":
            altitude -= distance
        if not 2 <= altitude <= self.settings.max_altitude_m:
            raise FlightRejected("Relative target altitude is outside configured limits")
        return Step("goto", point, altitude, origin)

    @staticmethod
    def _route_distance(points, steps):
        horizontal = sum(a.distance(b) for a, b in zip(points, points[1:]))
        vertical = sum(2 * abs(step.altitude_m - step.relative_origin.altitude_m)
                       for step in steps if step.relative_origin is not None)
        return horizontal + vertical

    def _battery_required(self, distance):
        return (self.settings.battery_reserve_percent + self.settings.takeoff_landing_percent
                + distance * self.settings.battery_percent_per_m)

    def _validate_safety_gate(self):
        t = self.adapter.telemetry
        if not t.fresh(self.clock(), "heartbeat", "gps", "position", "ekf", "battery", "home", "fence"):
            raise FlightRejected("Missing or stale flight telemetry")
        if not t.home_confirmed or t.home is None:
            raise FlightRejected("No valid home position")
        if t.gps_fix < 3 or not t.position_ok or t.position is None:
            raise FlightRejected("No valid 3D GPS fix and global position")
        if t.battery_percent is None or not 0 <= t.battery_percent <= 100:
            raise FlightRejected("No valid battery reading")
        if t.altitude_m is None or not -2 <= t.altitude_m <= self.settings.max_altitude_m:
            raise FlightRejected("Altitude is outside configured limits")
        if t.fence_breached:
            raise FlightRejected("Flight controller reports a geofence breach")
        if t.home.distance(t.position) > self.settings.radius_m:
            raise FlightRejected("Current position is outside the geofence")
        return t

    def start(self, plan):
        origin = next((step.relative_origin for step in plan.steps if step.relative_origin is not None), None)
        current = self.prepare(plan.calls, relative_origin=origin)
        if current.home.distance(plan.home) > 1.0 or current.steps != plan.steps:
            raise FlightRejected("Flight plan changed. Request a new preview")
        self.remaining = list(plan.steps)
        self.approved_home = plan.home
        self.watching = True
        self._advance()

    def _rtl_problem(self):
        t = self.adapter.telemetry
        now = self.clock()
        if not t.fresh(now, "home") or not t.home_confirmed or t.home is None:
            return "no fresh, valid home position"
        if (not t.fresh(now, "position", "gps", "ekf", "heartbeat") or not t.position_ok
                or t.position is None or t.gps_fix < 3):
            return "no fresh, valid vehicle position"
        if (t.fence_breached or t.home.distance(t.position) > self.settings.radius_m or t.altitude_m is None
                or not -2 <= t.altitude_m <= self.settings.max_altitude_m):
            return "return route is outside the approved flight envelope"
        minimum = self.settings.takeoff_landing_percent + t.home.distance(t.position) * self.settings.battery_percent_per_m
        if (not t.fresh(now, "battery") or t.battery_percent is None
                or not minimum <= t.battery_percent <= 100):
            return "no fresh battery reading sufficient for the return"
        try:
            self.adapter.require_failsafes(self.settings)
        except FlightRejected as exc:
            return str(exc)
        return None

    def interrupt(self, action):
        self.adapter.poll()
        if action == "rtl" and (reason := self._rtl_problem()):
            raise FlightRejected(f"Cannot RTL: {reason}. Use land to request landing.")
        self.remaining.clear()
        self.active = None
        if not self.adapter.command(Step(action)):
            if action == "rtl":
                raise FlightRejected("Flight controller did not acknowledge RTL. Use land to request landing.")
            raise FlightRejected(f"Flight controller did not acknowledge {action}")
        self.watching = True
        if action in {"rtl", "land"}:
            self.recovery = action
        return f"Flight controller accepted {action}"

    def _advance(self):
        if not self.remaining:
            self.active = None
            self.report("Flight plan complete")
            return
        step = self.remaining.pop(0)
        t = self.adapter.telemetry
        if step.relative_origin is not None:
            try:
                step.relative_origin.verify(RelativeOrigin.from_telemetry(self._validate_safety_gate(), self.clock()))
            except FlightRejected as exc:
                self.remaining.clear()
                self.active = None
                self.report(str(exc))
                return
        if step.point is not None:
            points = [t.position, step.point, *(item.point for item in self.remaining if item.point is not None), t.home]
            if any(t.home.distance(point) > self.settings.radius_m for point in points):
                self._recover("land", "Remaining flight route is outside the geofence. Requesting LAND")
                return
            distance = self._route_distance(points, (step, *self.remaining))
            if t.battery_percent < self._battery_required(distance):
                self._recover("rtl" if not self._rtl_problem() else "land", "Battery is too low for the remaining round trip")
                return
        if step.action == "rtl" and (reason := self._rtl_problem()):
            self._recover("land", f"Planned RTL unavailable: {reason}")
            return
        if not self.adapter.command(step):
            detail = getattr(self.adapter, "last_error", "")
            complaint = f"Flight controller did not acknowledge {step.action}"
            self._recover("land", f"{complaint}: {detail}" if detail else complaint)
            return
        self.active = step
        self.deadline = self.clock() + (90 if step.action in {"land", "rtl"} else 45)
        self.report(f"Flight controller accepted {step.action}")

    def _recover(self, action, reason, *, native=False):
        self.remaining.clear()
        self.active = None
        self.recovery = action
        self.report(reason)
        if not native and not self.adapter.command(Step(action)):
            self.adapter.heartbeat_enabled = False
            self.report("Recovery command unacknowledged. Waiting for the controller GCS failsafe")

    def tick(self):
        self.adapter.poll()
        if not self.watching:
            return
        t = self.adapter.telemetry
        now = self.clock()
        if self.recovery and t.fresh(now, "heartbeat") and not t.armed:
            self.recovery = None
            self.watching = False
            self.adapter.heartbeat_enabled = True
            self.report("Vehicle disarmed")
            return
        if self.active and self.active.action in {"land", "rtl"} and t.fresh(now, "heartbeat") and not t.armed:
            self._advance()
            self.watching = False
            return
        if not t.fresh(now, "heartbeat", "gps", "position", "ekf", "battery", "home", "fence"):
            if self.adapter.heartbeat_enabled:
                self.adapter.heartbeat_enabled = False
                self._recover("link loss", "Telemetry lost. Waiting for the controller GCS failsafe", native=True)
            return
        if self.recovery:
            return
        # The controller's fence response takes precedence over companion commands.
        if t.fence_breached:
            self._recover("fence failsafe", "Controller geofence breached. Waiting for native LAND", native=True)
            return
        if self.active and self.active.action == "arm" and t.armed and not t.home_confirmed and now < self.deadline:
            return
        if not t.home_confirmed or t.gps_fix < 3 or not t.position_ok or t.position is None or t.home is None:
            self._recover("land", "Global position or home lost. Requesting LAND")
            return
        home_distance = t.position.distance(t.home)
        if (home_distance > self.settings.radius_m or t.altitude_m is None
                or t.altitude_m > self.settings.max_altitude_m):
            self._recover("land", "Companion geofence breached. Requesting LAND")
            return
        if t.battery_percent is None or not 0 <= t.battery_percent <= 100:
            self._recover("land", "Battery reading unavailable. Requesting LAND")
            return
        if t.armed and t.battery_percent <= self._battery_required(home_distance) and t.mode not in {"RTL", "LAND"}:
            action = "rtl" if t.battery_percent > self.settings.battery_reserve_percent and not self._rtl_problem() else "land"
            self._recover(action, f"Battery has reached the return reserve. Requesting {action.upper()}")
            return
        if self.active is None:
            if not t.armed:
                self.watching = False
            return
        step = self.active
        mode = {"guided": "GUIDED", "hold": "BRAKE", "rtl": "RTL", "land": "LAND"}.get(step.action)
        if now >= self.deadline:
            self._recover("land", f"Timed out waiting for {step.action}. Requesting LAND")
            return
        if step.action in {"arm", "takeoff", "goto"} and t.mode != "GUIDED":
            self._recover("controller takeover", f"Controller left GUIDED for {t.mode}. Stopping the plan", native=True)
            return
        if step.action in {"takeoff", "goto"} and not t.armed:
            self._recover("controller takeover", "Vehicle disarmed. Stopping the plan", native=True)
            return
        if step.action in {"land", "rtl"}:
            reached = not t.armed
        elif mode:
            reached = t.mode == mode
        elif step.action == "arm":
            reached = t.armed
            if reached and self.approved_home.distance(t.home) > 1.0:
                self._recover("land", "Home moved after arming. Requesting LAND")
                return
        elif step.relative_origin is not None:
            reached = abs(t.altitude_m - step.altitude_m) <= 0.3 and t.position.distance(step.point) <= 0.45
        else:
            reached = abs(t.altitude_m - step.altitude_m) <= 0.7
            if step.point is not None:
                reached = reached and t.position.distance(step.point) <= 1.5
        if reached:
            self._advance()
