import unittest
from queue import Queue
from types import SimpleNamespace as Record
from unittest.mock import Mock

from dronepy.flight.airsim_backend import AirSimSITL
from dronepy.flight.airsim_watchdog import monitor
from dronepy.flight.command_handler import CommandHandler, FlightRejected
from dronepy.flight.flight_manager import FlightManager, FlightSettings, Step


class AirSimBackendTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.listVehicles.return_value = ["Drone1"]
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
