"""In-memory flight backend for the operator interface's default target."""

import time

from .flight_manager import Area, FlightSettings, Point, Telemetry


HOME = Point(-35.363261, 149.165230)


def mock_settings():
    return FlightSettings(
        45, 15, 5, 20, 0.04, 5,
        {"east marker": HOME.offset(90, 15), "north marker": HOME.offset(0, 20)},
        {"practice field": Area(HOME.offset(300, 10), HOME.offset(45, 20), 4)},
    )


class MockFlightBackend:
    def __init__(self):
        self.telemetry = Telemetry(position=HOME, home=HOME, altitude_m=0, battery_percent=100,
                                   gps_fix=3, position_ok=True, home_confirmed=True, mode="LOITER", heading_deg=0)
        self.heartbeat_enabled = True

    def poll(self):
        if self.heartbeat_enabled:
            self.telemetry.received.update(dict.fromkeys(
                ("heartbeat", "gps", "position", "ekf", "battery", "home", "fence", "heading"), time.monotonic()))

    def require_failsafes(self, settings):
        pass

    def command(self, step):
        t = self.telemetry
        modes = {"guided": "GUIDED", "hold": "BRAKE", "land": "LAND", "rtl": "RTL"}
        if step.action in modes:
            t.mode = modes[step.action]
        if step.action == "arm":
            t.armed = True
            t.home = t.position
        elif step.action in {"takeoff", "goto"}:
            t.altitude_m = step.altitude_m
            if step.point is not None:
                t.position = step.point
        elif step.action in {"land", "rtl"}:
            t.armed = False
            t.altitude_m = 0
            if step.action == "rtl":
                t.position = t.home
        return True

    def close(self):
        self.heartbeat_enabled = False
