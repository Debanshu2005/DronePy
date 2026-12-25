import json
import unittest
from pathlib import Path

from dronepy.flight.arducopter import ArduCopterSITL
from dronepy.flight.command_handler import CommandHandler, FlightRejected
from dronepy.flight.flight_manager import FlightManager, FlightSettings, Point, Telemetry


FIXTURE = Path(__file__).resolve().parents[1] / "places.sitl.example.json"


class MockAdapter:
    def __init__(self):
        self.commands = []
        self.heartbeat_enabled = True
        self.configured = True
        self.ack = True
        self.now = 10.0
        self.telemetry = Telemetry(
            position=Point(-35.363261, 149.165230), home=Point(-35.363261, 149.165230),
            altitude_m=0, battery_percent=95, gps_fix=3, position_ok=True, home_confirmed=True,
            mode="LOITER",
        )
        self.refresh()

    def refresh(self):
        self.telemetry.received.update(dict.fromkeys(("heartbeat", "gps", "position", "ekf", "battery", "home", "fence"), self.now))

    def poll(self):
        pass

    def require_failsafes(self, settings):
        if not self.configured:
            raise FlightRejected("Unverified SITL failsafe settings")

    def command(self, step):
        self.commands.append(step)
        return self.ack


class FlightStageOneTests(unittest.TestCase):
    def setUp(self):
        self.adapter = MockAdapter()
        self.state = self.adapter.telemetry
        self.settings = FlightSettings.load(FIXTURE)
        self.messages = []
        self.manager = FlightManager(self.adapter, self.settings, lambda: self.adapter.now, self.messages.append)
        self.handler = CommandHandler(self.manager)

    def actions(self):
        return [step.action for step in self.adapter.commands]

    def airborne(self):
        self.state.armed = True
        self.state.altitude_m = 5.0
        self.state.mode = "GUIDED"
        self.manager.watching = True

    def test_rejects_unregistered_calls_extra_arguments_and_bad_json(self):
        for output in (
            '```json {"calls": []}```', '{"calls": [], "calls": []}', '{"calls":[null]}',
            '{"calls":[{"name":"move","arguments":{"velocity":4}}]}',
            '{"calls":[{"name":"goto_place","arguments":{"lat":1,"place":"east marker"}}]}',
            '{"calls":[{"name":"goto_place","arguments":{}}]}',
            '{"calls":[{"name":"takeoff","arguments":{"altitude_m":true}}]}',
            '{"calls":[{"name":"takeoff","arguments":{"altitude_m":NaN}}]}',
            '{"calls":[{"name":"takeoff","arguments":{"altitude_m":1e999}}]}',
        ):
            with self.subTest(output=output), self.assertRaises(FlightRejected):
                self.handler.planner = lambda _: output
                self.handler.submit("test")
        self.assertEqual(self.actions(), [])

    def test_rejects_entire_batch_with_unknown_place(self):
        self.handler.planner = lambda _: json.dumps({"calls": [
            {"name": "takeoff", "arguments": {}}, {"name": "goto_place", "arguments": {"place": "unknown"}},
        ]})
        with self.assertRaisesRegex(FlightRejected, "Unknown saved place"):
            self.handler.submit("takeoff then go to unknown")
        self.assertEqual(self.actions(), [])

    def test_decline_and_confirmation_use_the_shown_plan(self):
        plan = self.handler.submit("takeoff to 6 m")
        self.assertEqual(plan.steps[-1].altitude_m, 6)
        self.assertEqual(self.actions(), [])
        self.handler.decline()
        with self.assertRaisesRegex(FlightRejected, "No plan"):
            self.handler.confirm()
        self.handler.submit("takeoff to 6 m")
        self.handler.confirm()
        self.state.mode = "GUIDED"
        self.manager.tick()
        self.state.armed = True
        self.manager.tick()
        self.assertEqual(self.actions(), ["guided", "arm", "takeoff"])
        self.assertEqual(self.adapter.commands[-1].altitude_m, 6)

    def test_shorthand_takeoff_waits_for_confirmation(self):
        with self.assertRaisesRegex(FlightRejected, r'Try "take off to 10 m"\.'):
            self.handler.submit("take off 10")
        plan = self.handler.submit("take off 10m")
        self.assertEqual(plan.steps[-1].altitude_m, 10)
        self.assertEqual(self.actions(), [])
        self.handler.confirm()
        self.assertEqual(self.actions(), ["guided"])

    def test_check_again_after_confirmation_then_reject_stale_data(self):
        self.handler.submit("takeoff")
        self.adapter.now += 4
        with self.assertRaisesRegex(FlightRejected, "stale"):
            self.handler.confirm()
        self.assertEqual(self.actions(), [])

    def test_takeoff_previews_new_home_after_landing_away_from_old_home(self):
        self.state.position = self.settings.places["east marker"]
        self.assertNotEqual(self.state.position, self.state.home)
        self.assertEqual(self.handler.submit("takeoff").home, self.state.position)
        self.handler.confirm()
        self.state.mode = "GUIDED"
        self.manager.tick()
        self.state.armed = True
        self.state.home = self.state.position
        self.manager.tick()
        self.assertEqual(self.actions(), ["guided", "arm", "takeoff"])

    def test_missing_home_gps_battery_position_altitude_and_fence_reject(self):
        for attr, value in (("home_confirmed", False), ("gps_fix", 2), ("position_ok", False),
                            ("battery_percent", None), ("battery_percent", 5), ("altitude_m", 25),
                            ("fence_breached", True), ("position", Point(-35.363261, 149.175230))):
            with self.subTest(attr=attr, value=value):
                original = getattr(self.state, attr)
                setattr(self.state, attr, value)
                with self.assertRaises(FlightRejected):
                    self.handler.submit("takeoff")
                setattr(self.state, attr, original)
        self.state.received.pop("heartbeat")
        with self.assertRaisesRegex(FlightRejected, "stale"):
            self.handler.submit("takeoff")
        self.assertEqual(self.actions(), [])

    def test_round_trip_budget_and_survey_route(self):
        self.airborne()
        goto = self.handler.submit("go to east marker")
        one_way = self.state.home.distance(self.settings.places["east marker"])
        self.assertAlmostEqual(goto.distance_m, 2 * one_way)
        self.state.battery_percent = goto.battery_required_percent - 0.1
        with self.assertRaisesRegex(FlightRejected, "Round trip"):
            self.handler.submit("go to east marker")
        self.state.battery_percent = 95
        plan = self.handler.submit("survey practice field")
        self.assertEqual(len(plan.steps), 4)
        self.assertLess(plan.steps[0].point.longitude, plan.steps[1].point.longitude)
        self.assertGreater(plan.steps[2].point.longitude, plan.steps[3].point.longitude)

    def test_registered_hold_waits_for_confirmation(self):
        self.airborne()
        plan = self.handler.submit("hold")
        self.assertEqual(plan.steps[0].action, "hold")
        self.assertEqual(self.actions(), [])
        self.handler.confirm()
        self.assertEqual(self.actions(), ["hold"])

    def test_stop_and_land_bypass_planner_confirmation_and_stale_telemetry(self):
        self.handler.submit("takeoff")
        self.handler.planner = lambda _: self.fail("direct command invoked planner")
        self.state.received.clear()
        self.assertIn("accepted hold", self.handler.submit("  STOP "))
        self.assertIn("accepted land", self.handler.submit("land"))
        self.assertEqual(self.actions(), ["hold", "land"])
        with self.assertRaisesRegex(FlightRejected, "No plan pending"):
            self.handler.confirm()

    def test_only_whole_commands_bypass_the_planner(self):
        instructions = []
        def reject(instruction):
            instructions.append(instruction)
            return '{"calls": []}'
        self.handler.planner = reject
        for text in ("stop!", "do not land", "RTL when ready"):
            with self.assertRaises(FlightRejected):
                self.handler.submit(text)
        self.assertEqual(instructions, ["stop!", "do not land", "RTL when ready"])
        self.assertEqual(self.actions(), [])

    def test_rtl_bypasses_planner_and_fails_closed_with_landing_offer(self):
        self.airborne()
        self.handler.planner = lambda _: self.fail("direct RTL invoked planner")
        self.state.home_confirmed = False
        with self.assertRaisesRegex(FlightRejected, "home position.*Use land"):
            self.handler.submit("rtl")
        self.state.home_confirmed = True
        self.state.position_ok = False
        with self.assertRaisesRegex(FlightRejected, "vehicle position.*Use land"):
            self.handler.submit("RTL")
        self.assertEqual(self.actions(), [])
        self.state.position_ok = True
        self.assertIn("accepted rtl", self.handler.submit("RTL"))
        self.assertEqual(self.actions(), ["rtl"])

    def test_rtl_rejects_stale_home_or_unauthorized_return_altitude(self):
        self.airborne()
        self.state.received["home"] -= 4
        with self.assertRaisesRegex(FlightRejected, "home position.*Use land"):
            self.handler.submit("rtl")
        self.adapter.refresh()
        self.state.altitude_m = 22
        with self.assertRaisesRegex(FlightRejected, "flight envelope.*Use land"):
            self.handler.submit("rtl")
        self.assertEqual(self.actions(), [])

    def test_low_battery_in_flight_requests_rtl_or_land(self):
        self.airborne()
        self.state.battery_percent = 24
        self.manager.tick()
        self.manager.tick()
        self.assertEqual(self.actions(), ["rtl"])
        self.manager.recovery = None
        self.state.battery_percent = 19
        self.manager.tick()
        self.assertEqual(self.actions(), ["rtl", "land"])

    def test_telemetry_loss_discards_route_stops_heartbeat_and_does_not_resume(self):
        self.airborne()
        self.handler.submit("survey practice field")
        self.handler.confirm()
        self.state.received["position"] -= 4
        self.manager.tick()
        self.assertFalse(self.adapter.heartbeat_enabled)
        self.adapter.refresh()
        self.manager.tick()
        self.assertFalse(self.adapter.heartbeat_enabled)
        self.assertEqual(self.actions(), ["goto"])
        self.assertIsNone(self.manager.active)
        self.assertEqual(self.manager.remaining, [])
        self.state.armed = False
        self.manager.tick()
        self.assertTrue(self.adapter.heartbeat_enabled)

    def test_companion_geofence_requests_land_controller_breach_defers_to_fc(self):
        self.airborne()
        self.state.altitude_m = 16
        self.manager.tick()
        self.assertEqual(self.actions(), ["land"])
        self.manager.recovery = None
        self.state.fence_breached = True
        self.manager.tick()
        self.assertEqual(self.actions(), ["land"])
        self.assertEqual(self.manager.recovery, "fence failsafe")

    def test_unacknowledged_land_is_reported_and_recovery_withdraws_heartbeat(self):
        self.airborne()
        self.adapter.ack = False
        with self.assertRaisesRegex(FlightRejected, "did not acknowledge land"):
            self.handler.submit("land")
        self.state.altitude_m = 16
        self.manager.tick()
        self.assertFalse(self.adapter.heartbeat_enabled)
        self.assertIn("unacknowledged", self.messages[-1])

    def test_unverified_controller_failsafes_block_a_new_plan(self):
        adapter = object.__new__(ArduCopterSITL)
        adapter.parameters = {}
        with self.assertRaisesRegex(FlightRejected, "FS_GCS_ENABLE=5"):
            adapter.require_failsafes(self.settings)
        self.adapter.configured = False
        with self.assertRaisesRegex(FlightRejected, "Unverified"):
            self.handler.submit("takeoff")
        self.assertEqual(self.actions(), [])


if __name__ == "__main__":
    unittest.main()
