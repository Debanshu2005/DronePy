import math
import unittest
from unittest.mock import Mock

from dronepy.flight.airsim_backend import AirSimSITL
from dronepy.flight.command_handler import CommandHandler, FlightRejected
from dronepy.flight.flight_manager import FlightManager, FlightSettings
from dronepy.planner.function_calls import FunctionPlanner, calls_json
from tests.test_flight_stage1 import FIXTURE, MockAdapter


class RelativeFlightTests(unittest.TestCase):
    def setUp(self):
        self.adapter = MockAdapter()
        self.state = self.adapter.telemetry
        self.state.armed, self.state.mode, self.state.altitude_m = True, "GUIDED", 6
        self.state.record_mavlink_heading(9000, self.adapter.now)
        self.settings = FlightSettings.load(FIXTURE)
        self.manager = FlightManager(self.adapter, self.settings, lambda: self.adapter.now, lambda _: None)
        self.model = Mock(side_effect=AssertionError("The model has no role in relative movement"))
        self.planner = FunctionPlanner(self.model, self.settings.places, self.settings.areas,
                                       self.settings.max_altitude_m, self.settings.aliases)
        self.handler = CommandHandler(self.manager)

    def test_six_directions_in_heading_frame(self):
        for direction, bearing, altitude in (
            ("forward", 90, 6), ("right", 180, 6), ("backward", 270, 6), ("left", 0, 6),
            ("up", None, 8), ("down", None, 4),
        ):
            with self.subTest(direction=direction):
                calls, source = self.planner.select(f"Move {direction} 2 metres.", allow_unparsed_non_takeoff=True)
                self.assertEqual(source, "grounded")
                self.assertEqual(calls_json(calls)["calls"][0]["arguments"], {"direction": direction, "distance_m": 2})
                plan = self.manager.prepare(calls)
                step = plan.steps[-1]
                self.assertEqual(step.altitude_m, altitude)
                origin = self.state.position
                if bearing is None:
                    self.assertEqual(step.point, origin)
                    self.assertEqual(plan.distance_m, 4)
                else:
                    self.assertAlmostEqual(origin.distance(step.point), 2, places=5)
                    south = (step.point.latitude - origin.latitude) * 111_195
                    east = ((step.point.longitude - origin.longitude) * 111_195
                            * math.cos(math.radians(origin.latitude)))
                    self.assertAlmostEqual(south, 2 * math.cos(math.radians(bearing)), places=4)
                    self.assertAlmostEqual(east, 2 * math.sin(math.radians(bearing)), places=4)
        self.assertEqual(self.adapter.commands, [])

    def test_confirmation_and_units(self):
        preview = self.handler.submit("move left 10 ft")
        self.assertIn("Move left 3.048 metres", preview.describe())
        self.assertEqual(self.adapter.commands, [])
        self.handler.confirm()
        self.assertEqual(self.adapter.commands, [preview.steps[-1]])

    def test_clarifies_go_back_and_routes_exact_home_commands(self):
        with self.assertRaisesRegex(FlightRejected, "What do you mean"):
            self.handler.submit("go back")
        for command in ("go back home", "come back"):
            self.assertEqual(self.handler.submit(command), "Flight controller accepted rtl")
        self.assertEqual([step.action for step in self.adapter.commands], ["rtl", "rtl"])

    def test_conditions_and_negation_are_screened_before_inference(self):
        for request in ("if safe, move right 4 m", "do not move left 2 m"):
            with self.subTest(request=request), self.assertRaises(FlightRejected):
                self.planner.select(request, allow_unparsed_non_takeoff=True)
        self.model.assert_not_called()

    def test_model_distance_is_replaced_by_text_and_ambiguous_measurements_reject(self):
        self.model.side_effect = None
        self.model.return_value = '{"calls":[{"name":"move_relative","arguments":{"direction":"left","distance_m":20}}]}'
        calls, _ = self.planner.select("A shift of 10 ft to the left, thanks", allow_unparsed_non_takeoff=True)
        self.assertEqual(calls_json(calls)["calls"][0]["arguments"], {"direction": "left", "distance_m": 3.048})
        for request in ("move left 2", "leftward, if possible", "a shift to the right by 2 m",
                        "move left 5 m or left 2 m", "a shift left by minus 4 metres"):
            with self.subTest(request=request), self.assertRaises(FlightRejected):
                self.planner.select(request, allow_unparsed_non_takeoff=True)
        self.assertEqual(self.adapter.commands, [])

    def test_rejects_stale_or_changed_heading_out_of_bounds_and_drained_battery(self):
        self.handler.submit("move left 3 m")
        self.state.record_mavlink_heading(10000, self.adapter.now)
        with self.assertRaisesRegex(FlightRejected, "moved or turned"):
            self.handler.confirm()
        self.state.received["heading"] -= 4
        with self.assertRaisesRegex(FlightRejected, "fresh vehicle heading"):
            self.handler.submit("move left 3 m")
        self.state.record_mavlink_heading(9000, self.adapter.now)
        self.state.position = self.state.home.offset(90, self.settings.radius_m - 1)
        with self.assertRaisesRegex(FlightRejected, "geofence"):
            self.handler.submit("move forward 5 m")
        self.state.position = self.state.home
        with self.assertRaisesRegex(FlightRejected, "target altitude"):
            self.handler.submit("move down 5 m")
        self.state.battery_percent = self.settings.battery_reserve_percent
        with self.assertRaisesRegex(FlightRejected, "Round trip"):
            self.handler.submit("move left 4 m")
        self.assertEqual(self.adapter.commands, [])

    def test_unknown_mavlink_heading_and_airsim_ned_quaternion(self):
        self.state.record_mavlink_heading(65535, self.adapter.now)
        self.assertIsNone(self.state.heading_deg)
        quaternion = Mock(x_val=0, y_val=0, z_val=math.sqrt(0.5), w_val=math.sqrt(0.5))
        self.assertAlmostEqual(AirSimSITL._heading(quaternion), 90)
        self.assertIsNone(AirSimSITL._heading(None))
