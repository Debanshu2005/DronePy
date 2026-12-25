import asyncio
import importlib.util
import unittest
from threading import Event

if importlib.util.find_spec("textual") is None:
    raise unittest.SkipTest("Install DronePy's tui extra to run Textual tests")

from textual.screen import ModalScreen

from dronepy.flight.command_handler import FlightRejected
from dronepy.flight.mock_backend import MockFlightBackend, mock_settings
from dronepy.flight.preview import PREVIEW_WARNING
from dronepy.flight.tui_worker import Target
from dronepy.tui import DroneTUI


class RecordingMock(MockFlightBackend):
    def __init__(self):
        super().__init__()
        self.commands = []
        self.closed = Event()

    def command(self, step):
        self.commands.append(step.action)
        return super().command(step)

    def close(self):
        super().close()
        self.closed.set()


async def see(predicate, description, timeout=3):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.025)
    raise AssertionError(f"Timed out waiting for {description}")


async def submit(app, pilot, instruction):
    command = app.dashboard.query_one("#command")
    command.focus()
    command.value = instruction
    await pilot.press("enter")


class TerminalFlightTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.backend = RecordingMock()
        self.target = Target("MOCK", "Mock autopilot", "Rules only", lambda: self.backend, mock_settings())

    def app(self, **options):
        return DroneTUI(self.target, **options)

    async def test_enter_previews_then_separate_confirmation_works_once_at_80_by_24(self):
        app = self.app(plain=True, splash=False)
        async with app.run_test(size=(80, 24)) as pilot:
            await submit(app, pilot, "Please Take Off to 6 m.")
            await see(lambda: app.preview_token is not None, "takeoff preview")
            self.assertEqual(self.backend.commands, [])
            text = app.dashboard.query_one("#plan-text").render().plain
            self.assertIn(PREVIEW_WARNING, text)
            self.assertIn("Original request: Please Take Off to 6 m.\n1. Take off to 6", text)
            for widget in ("#command", "#plan", "#map", "#log", "#stop", "#confirm"):
                region = app.dashboard.query_one(widget).region
                self.assertTrue(0 <= region.x < region.right <= 80, widget)
                self.assertTrue(0 <= region.y < region.bottom <= 24, widget)
            await submit(app, pilot, "confirm")
            self.assertEqual(self.backend.commands, [])
            await pilot.press("up")
            self.assertEqual(app.dashboard.query_one("#command").value, "confirm")
            await pilot.press("ctrl+y", "ctrl+y")
            await see(lambda: app.view.telemetry.altitude_m == 6, "confirmed takeoff")
            self.assertEqual(self.backend.commands, ["guided", "arm", "takeoff"])
        self.assertTrue(self.backend.closed.wait(2))

    async def test_cancel_and_old_token_do_not_confirm_the_new_plan(self):
        app = self.app(splash=False)
        async with app.run_test() as pilot:
            await submit(app, pilot, "takeoff")
            await see(lambda: app.preview_token is not None, "first plan")
            old_token = app.preview_token
            await pilot.click("#cancel")
            await see(lambda: app.preview_token is None, "canceled plan")
            await submit(app, pilot, "takeoff to 7 m")
            await see(lambda: app.preview_token is not None, "second plan")
            app.flight.send("confirm", old_token)
            await see(lambda: app.flight.commands.empty(), "stale confirmation processed")
            self.assertEqual(self.backend.commands, [])
            await pilot.click("#confirm")
            await see(lambda: app.view.telemetry.altitude_m == 7, "second plan confirmed")

    async def test_preview_expires(self):
        app = self.app(splash=False, preview_seconds=0.7)
        async with app.run_test() as pilot:
            await submit(app, pilot, "takeoff")
            await see(lambda: app.preview_token is not None, "expiring preview")
            await see(lambda: app.preview_token is None, "preview expiry")
            await pilot.press("ctrl+y")
            self.assertEqual(self.backend.commands, [])

    async def test_emergencies_during_blocked_model_and_modal_dialog(self):
        started, released = Event(), Event()

        def slow_model(prompt, schema):
            started.set()
            released.wait(5)
            return '{"calls":[{"name":"goto_place","arguments":{"place":"east marker"}}]}'

        app = self.app(splash=False, completion=slow_model)
        try:
            async with app.run_test() as pilot:
                await submit(app, pilot, "Bring the drone to east marker")
                await see(started.is_set, "busy model")
                await app.push_screen(ModalScreen())
                for key, command in (("f2", "hold"), ("f4", "rtl"), ("f3", "land")):
                    await pilot.press(key)
                    await see(lambda: self.backend.commands and self.backend.commands[-1] == command, key)
                self.assertFalse(released.is_set())
                app.pop_screen()
                released.set()
                await see(lambda: not app.view.busy, "inference completion")
                self.assertIsNone(app.preview_token)
                self.assertEqual(self.backend.commands, ["hold", "rtl", "land"])
        finally:
            released.set()

    async def test_splash_skips_with_a_key_and_emergency_button_dispatches(self):
        app = self.app(plain=True)
        async with app.run_test(size=(80, 24)) as pilot:
            self.assertIsNot(app.screen, app.dashboard)
            await pilot.press("enter")
            await see(lambda: app.screen is app.dashboard, "splash dismissed")
            self.assertEqual(self.backend.commands, [])
            await pilot.click("#stop")
            await see(lambda: self.backend.commands == ["hold"], "STOP button")

    async def test_splash_closes_automatically_without_a_keypress(self):
        app = self.app()
        async with app.run_test(size=(80, 24)):
            self.assertIsNot(app.screen, app.dashboard)
            await see(lambda: app.screen is app.dashboard, "automatic splash dismissal")
            self.assertEqual(self.backend.commands, [])

    async def test_emergency_buttons_dispatch_stop_land_and_rtl(self):
        app = self.app(splash=False)
        async with app.run_test(size=(80, 24)) as pilot:
            for button, expected in (("#stop", "hold"), ("#land", "land"), ("#rtl", "rtl")):
                await pilot.click(button)
                await see(lambda: self.backend.commands and self.backend.commands[-1] == expected, button)
            self.assertEqual(self.backend.commands, ["hold", "land", "rtl"])

    async def test_ctrl_c_exits_from_command_input_and_closes_the_link(self):
        app = self.app(splash=False)
        async with app.run_test(size=(80, 24)) as pilot:
            await see(lambda: app.view.link == "LINKED", "mock connection")
            app.dashboard.query_one("#command").focus()
            await pilot.press("ctrl+q")
            self.assertFalse(app.flight.stopping.is_set())
            await pilot.press("ctrl+c")
            await see(self.backend.closed.is_set, "Ctrl+C closing the connection")
        self.assertFalse(self.backend.heartbeat_enabled)

    async def test_controller_fault_closes_the_link(self):
        app = self.app(splash=False)
        fault = Event()
        poll = self.backend.poll

        def failing_poll():
            if fault.is_set():
                raise FlightRejected("Controller link fault")
            poll()

        self.backend.poll = failing_poll
        async with app.run_test() as pilot:
            await submit(app, pilot, "takeoff")
            await see(lambda: app.preview_token is not None, "takeoff preview")
            await pilot.press("ctrl+y")
            await see(lambda: app.view.telemetry and app.view.telemetry.armed, "armed vehicle")
            fault.set()
            await see(self.backend.closed.is_set, "backend close on controller fault")
            await see(lambda: app.view.link == "DISCONNECTED", "fault shown in header")
            self.assertFalse(self.backend.heartbeat_enabled)
