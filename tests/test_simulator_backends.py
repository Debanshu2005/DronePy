import json
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from types import SimpleNamespace as Record
from unittest.mock import Mock

from dronepy.flight.airsim_backend import AirSimSITL
from dronepy.flight.airsim_watchdog import monitor
from dronepy.flight.arducopter import ArduCopterSITL
from dronepy.flight.command_handler import CommandHandler, FlightRejected
from dronepy.flight.flight_manager import FlightManager, FlightSettings, Step
from dronepy.flight.px4 import PX4Link, PX4SITL, native_fence_sample, native_position_sample
from dronepy.flight.simulator_config import SimulatorConfig


class SimulatorSelectionTests(unittest.TestCase):
    def test_loads_explicit_backend_and_places_file(self):
        path = Path(__file__).resolve().parents[1] / "flight.sitl.example.json"
        config = SimulatorConfig.load(path)
        self.assertEqual(config.backend, "ardupilot")
        self.assertEqual(config.places.parent, path.parent)

    def test_px4_config_requires_an_explicit_local_listener(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flight.json"
            config = {"backend": "px4", "port": 14540, "places": "places.json"}
            path.write_text(json.dumps(config), encoding="utf-8")
            with self.assertRaisesRegex(FlightRejected, "px4_listener"):
                SimulatorConfig.load(path)
            config["px4_listener"] = "build/bin/px4-listener"
            path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(SimulatorConfig.load(path).px4_listener, path.parent / "build/bin/px4-listener")

    def test_ardupilot_refuses_px4_heartbeat_before_target_exists(self):
        protocol = Record(MAV_COMP_ID_AUTOPILOT1=1, MAV_AUTOPILOT_INVALID=8,
                          MAV_AUTOPILOT_ARDUPILOTMEGA=3, MAV_TYPE_QUADROTOR=2)
        adapter = object.__new__(ArduCopterSITL)
        adapter.protocol, adapter._target, adapter.heartbeat_enabled = protocol, None, False
        message = Record(get_type=lambda: "HEARTBEAT", get_srcSystem=lambda: 1,
                         get_srcComponent=lambda: 1, autopilot=12, type=2)
        with self.assertRaisesRegex(FlightRejected, "different autopilot"):
            adapter._receive(message, 0)
        self.assertIsNone(adapter._target)

    def test_px4_refuses_ardupilot_and_mixed_controller_streams(self):
        protocol = Record(MAV_COMP_ID_AUTOPILOT1=1, MAV_AUTOPILOT_INVALID=8,
                          MAV_AUTOPILOT_PX4=12, MAV_TYPE_QUADROTOR=2)
        link = object.__new__(PX4Link)
        link.protocol = protocol
        link.target = link.fault = None
        message = Record(get_type=lambda: "HEARTBEAT", get_srcSystem=lambda: 1,
                         get_srcComponent=lambda: 1, autopilot=3, type=2)
        self.assertFalse(link._from_controller(("127.0.0.1", 14580), message))
        self.assertIn("different autopilot", link.fault)
        link.fault = None
        message.autopilot = 12
        self.assertTrue(link._from_controller(("127.0.0.1", 14580), message))
        self.assertFalse(link._from_controller(("127.0.0.1", 14581), message))
        self.assertIn("multiple flight controllers", link.fault)

    def test_px4_does_not_treat_manual_mode_as_navigation_after_takeoff(self):
        adapter = object.__new__(PX4SITL)
        adapter.telemetry = Record(mode=None)
        adapter._guided = adapter._started_takeoff = True
        adapter._mode = "MANUAL"
        adapter._refresh_mode()
        self.assertEqual(adapter.telemetry.mode, "MANUAL")

    def test_px4_requires_complete_fresh_native_fence_state(self):
        response = ("timestamp: 12435 (0.25 seconds ago)\n"
                    "geofence_max_dist_triggered: False\n"
                    "geofence_max_alt_triggered: True\n"
                    "geofence_custom_fence_triggered: False\n")
        self.assertEqual(native_fence_sample(response), (12435, 0.25, True))
        self.assertIsNone(native_fence_sample(response.replace("0.25", "3.25")))
        self.assertIsNone(native_fence_sample(response.replace("geofence_max_alt_triggered: True\n", "")))

    def test_px4_native_position_requires_absolute_position_and_rejects_dead_reckoning(self):
        response = ("timestamp: 12435 (0.25 seconds ago)\n"
                    "lat_lon_valid: True\n"
                    "alt_valid: True\n"
                    "dead_reckoning: False\n")
        self.assertEqual(native_position_sample(response), (12435, 0.25, True))
        self.assertEqual(native_position_sample(response.replace("False", "True")), (12435, 0.25, False))
        self.assertEqual(native_position_sample(response.replace("alt_valid: True", "alt_valid: False")),
                         (12435, 0.25, False))
        self.assertIsNone(native_position_sample(response.replace("0.25", "3.25")))


class AirSimBackendTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.listVehicles.return_value = ["Drone1"]
        self.client.getSettingsString.return_value = '{"SimMode":"Multirotor","Vehicles":{"Drone1":{"VehicleType":"SimpleFlight"}}}'
        self.watchdog = Mock(ready=True)
        self.position = Record(latitude=-35.36, longitude=149.16)
        self.client.getHomeGeoPoint.return_value = self.position
        self.state = Record(timestamp=1, landed_state=0, gps_location=self.position,
                            kinematics_estimated=Record(position=Record(z_val=0)))
        self.client.getMultirotorState.return_value = self.state
        self.client.getGpsData.return_value = Record(is_valid=True, gnss=Record(fix_type=3))
        self.now = 0
        self.adapter = AirSimSITL(41451, "Drone1", client=self.client, watchdog=self.watchdog, clock=lambda: self.now)

    def test_mock_backend_uses_shared_confirmation_and_stale_emergency_bypass(self):
        settings = FlightSettings.load("places.sitl.example.json")
        handler = CommandHandler(FlightManager(self.adapter, settings, clock=lambda: self.now, report=lambda _: None))
        handler.submit("takeoff")
        self.client.armDisarm.assert_not_called()
        self.now = 4
        with self.assertRaisesRegex(FlightRejected, "stale"):
            handler.confirm()
        handler.submit("stop")
        handler.submit("land")
        self.client.hoverAsync.assert_called_once_with(vehicle_name="Drone1")
        self.client.landAsync.assert_called_once_with(vehicle_name="Drone1")
        with self.assertRaisesRegex(FlightRejected, "Use land"):
            handler.submit("rtl")

    def test_watchdog_is_required_before_arm_and_lands_on_loss(self):
        self.watchdog.ready = False
        self.assertFalse(self.adapter.command(Step("arm")))
        self.client.armDisarm.assert_not_called()
        for packets in ((b"1", None), (b"1",)):
            pulses = Queue()
            for packet in packets:
                pulses.put(packet)
            recover = Mock()
            monitor(pulses, recover, timeout=0.01)
            recover.assert_called_once_with()

    def test_refuses_airsim_rpc_vehicle_with_different_controller(self):
        self.client.getSettingsString.return_value = '{"SimMode":"Multirotor","Vehicles":{"Drone1":{"VehicleType":"PX4Multirotor"}}}'
        with self.assertRaisesRegex(FlightRejected, "SimpleFlight"):
            AirSimSITL(41451, "Drone1", client=self.client, watchdog=self.watchdog)
        self.client.armDisarm.assert_not_called()

    def test_mock_named_vehicle_rtl_dispatches_landing_when_home_is_reached(self):
        self.adapter.poll()
        self.assertTrue(self.adapter.command(Step("arm")))
        self.state.timestamp = 2
        self.state.landed_state = 1
        self.state.kinematics_estimated.position.z_val = -5
        self.now = 0.3
        self.adapter.poll()
        self.assertTrue(self.adapter.command(Step("rtl")))
        self.client.moveToPositionAsync.assert_called_once_with(0, 0, -5, 2, vehicle_name="Drone1")
        self.state.timestamp = 3
        self.now = 0.6
        self.adapter.poll()
        self.client.landAsync.assert_called_once_with(vehicle_name="Drone1")
