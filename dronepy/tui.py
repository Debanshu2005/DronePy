"""Textual operator interface for the shared simulator flight session."""

import argparse
import os
import sys
import time
from queue import Empty

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, RichLog, Static

from .flight.command_handler import DIRECT_COMMANDS, FlightRejected
from .flight.flight_manager import FlightSettings
from .flight.mock_backend import MockFlightBackend, mock_settings
from .flight.preview import PREVIEW_WARNING, request_line, visible_text
from .flight.simulator_config import SimulatorConfig
from .flight.tui_worker import FlightView, FlightWorker, Target


QUADCOPTER = (
    "   {0}                   {0}   \n"
    "   ▀█▀                   ▀█▀   \n"
    "    ▀████▄         ▄████▀    \n"
    "         ▀██▄ ▄██▄██▀         \n"
    "           █████████           \n"
    "           ▀█▄███▄█▀           \n"
    "         ▄██▀ ▀██▀▀██▄         \n"
    "    ▄████▀         ▀████▄    \n"
    "   ▄█▄                   ▄█▄   \n"
    "   {0}                   {0}   "
)
LETTER_PIXELS = {
    "D": ("### ", "#  #", "#  #", "#  #", "### "),
    "R": ("### ", "#  #", "### ", "# # ", "#  #"),
    "O": (" ## ", "#  #", "#  #", "#  #", " ## "),
    "N": ("#  #", "## #", "# ##", "#  #", "#  #"),
    "E": ("####", "#   ", "### ", "#   ", "####"),
    "P": ("### ", "#  #", "### ", "#   ", "#   "),
    "Y": ("#  #", "#  #", " ## ", " ## ", " ## "),
}
WORDMARK = "\n".join(" ".join(LETTER_PIXELS[ch][row] for ch in "DRONEPY").replace("#", "█")
                     for row in range(5))
ASCII_LOGO = "o---o\n \\#/ \n /#\\ \no---o"


class Splash(ModalScreen):
    AUTO_FOCUS = None

    def __init__(self, plain):
        super().__init__()
        self.plain = plain
        self.frame = 0

    def compose(self):
        yield Static(id="splash-art", markup=False)
        with Horizontal(id="splash-controls"):
            yield Button("STOP F2", id="stop", classes="emergency")
            yield Button("LAND F3", id="land", classes="emergency")
            yield Button("RTL F4", id="rtl", classes="emergency")

    def on_mount(self):
        self._frame()
        if not self.plain:
            self.set_interval(0.10, self._frame)
        self.set_timer(0.9, self._close)

    def _close(self):
        if self.app.screen is self:
            self.dismiss()

    def _frame(self):
        if self.plain:
            art = ASCII_LOGO + "\n\nDRONEPY"
        else:
            rotor = ("▀▀▀▀▀", " ▄█▄ ", "▄▄▄▄▄", " ▀█▀ ")[self.frame % 4]
            art = QUADCOPTER.format(rotor) + "\n\n" + WORDMARK
        self.query_one("#splash-art", Static).update(art + "\n\nPress any key to skip")
        self.frame += 1

    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        self._close()


class CommandInput(Input):
    BINDINGS = [
        Binding("up", "recall(-1)", show=False),
        Binding("down", "recall(1)", show=False),
    ]

    def __init__(self):
        super().__init__(placeholder="Enter a flight instruction", id="command")
        self.history = []
        self.cursor = 0
        self.draft = ""

    def remember(self, request):
        if not self.history or self.history[-1] != request:
            self.history.append(request)
        self.cursor = len(self.history)
        self.draft = ""
        self.value = ""

    def action_recall(self, change):
        if self.cursor == len(self.history):
            self.draft = self.value
        self.cursor = min(len(self.history), max(0, self.cursor + change))
        self.value = self.history[self.cursor] if self.cursor < len(self.history) else self.draft
        self.cursor_position = len(self.value)


def map_text(telemetry, places, route, width, rows, *, plain):
    if telemetry is None or telemetry.home is None or telemetry.position is None:
        return "Waiting for position"
    home, current = telemetry.home, telemetry.position
    targets = [home, current, *places.values(), *route]
    west, east = min(p.longitude for p in targets), max(p.longitude for p in targets)
    south, north = min(p.latitude for p in targets), max(p.latitude for p in targets)
    dx, dy = max(east - west, 0.00001), max(north - south, 0.00001)
    west -= dx * 0.1
    north += dy * 0.1
    grid = [[" "] * width for _ in range(rows)]

    def project(point):
        return round((point.longitude - west) / (dx * 1.2) * (width - 1)), round(
            (north - point.latitude) / (dy * 1.2) * (rows - 1))

    start = current
    for end in route:
        x, y = project(start)
        xx, yy = project(end)
        length = max(abs(xx - x), abs(yy - y), 1)
        for index in range(length + 1):
            grid[round(y + (yy - y) * index / length)][round(x + (xx - x) * index / length)] = "." if plain else "·"
        start = end
    marks = "123456789abcdefghijklmnopqrstuvwxyz"
    sites = [(point, marks[index] if index < len(marks) else "+") for index, point in enumerate(places.values())]
    for point, mark in [*sites, (home, "H"), (current, "D" if current != home else "@")]:
        x, y = project(point)
        grid[y][x] = mark
    names = "  ".join(f"{mark} {visible_text(name, ascii_only=plain)}" for name, (_, mark) in zip(places, sites))
    return "\n".join("".join(line).rstrip() for line in grid) + "\nH home  D drone  @ both\n" + names


class DroneTUI(App, inherit_bindings=False):
    TITLE = "DronePy"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit", priority=True),
        Binding("f2", "emergency('stop')", "STOP", priority=True),
        Binding("f3", "emergency('land')", "LAND", priority=True),
        Binding("f4", "emergency('rtl')", "RTL", priority=True),
        Binding("ctrl+y", "confirm_plan", "Confirm", priority=True),
        Binding("escape", "cancel_plan", "Cancel", priority=True),
    ]
    CSS = """
    Screen { background: #09121b; color: #e6f0f5; }
    #status { height: 1; padding: 0 1; background: #132936; color: #73e0ed; text-style: bold; }
    #status.hardware { background: #8c2128; color: white; }
    #command { height: 3; background: #10202c; border: tall #26a8b9; }
    #controls, #splash-controls { height: 3; }
    #splash-controls { width: auto; align-horizontal: center; }
    #controls Button, #splash-controls Button { width: auto; min-width: 10; margin-right: 1; }
    .emergency { background: #59331c; color: #ffd18a; }
    #confirm { background: #135464; color: #e6faff; }
    #workspace { height: 1fr; min-height: 10; }
    #plan { width: 3fr; border: round #26a8b9; padding: 0 1; background: #101e2b; }
    #plan-text { height: auto; }
    #side { width: 2fr; }
    #drone { height: 4; border: round #26a8b9; padding: 0 1; background: #101e2b; }
    #map { height: 1fr; border: round #26a8b9; padding: 0 1; background: #101e2b; }
    #log { height: 6; border: round #426372; padding: 0 1; background: #101e2b; }
    Splash { align: center middle; background: #09121b; }
    #splash-art { width: auto; height: auto; padding: 0 2; color: #73e0ed; text-align: center; text-style: bold; }
    .plain #plan, .plain #drone, .plain #map, .plain #log, .plain #command { border: ascii; }
    """

    def __init__(self, target, *, plain=False, splash=True, completion=None, preview_seconds=30):
        super().__init__()
        self.target = target
        self.plain = plain
        self.show_splash = splash
        self.flight = FlightWorker(target, completion=completion, preview_seconds=preview_seconds)
        self.model = target.model
        self.view = FlightView("CONNECTING" if target.connect else "BLOCKED")
        self.preview_token = None
        self._plan_text = None
        self.confirmation_sent = False

    def compose(self) -> ComposeResult:
        yield Static(id="status", markup=False)
        yield CommandInput()
        with Horizontal(id="controls"):
            yield Button("STOP F2", id="stop", classes="emergency")
            yield Button("LAND F3", id="land", classes="emergency")
            yield Button("RTL F4", id="rtl", classes="emergency")
            yield Button("Confirm ^Y", id="confirm", disabled=True)
            yield Button("Cancel Esc", id="cancel", disabled=True)
        with Horizontal(id="workspace"):
            with VerticalScroll(id="plan"):
                yield Static(id="plan-text", markup=False)
            with Vertical(id="side"):
                yield Static(id="drone", markup=False)
                yield Static(id="map", markup=False)
        yield RichLog(id="log", wrap=True, markup=False, max_lines=250)

    def on_mount(self):
        self.dashboard = self.screen
        self.dashboard.set_class(self.plain, "plain")
        for name, title in (("plan", "Plan"), ("drone", "Drone"), ("map", "Map"), ("log", "Flight log")):
            self.dashboard.query_one(f"#{name}").border_title = title
        self.dashboard.query_one("#status").set_class(self.target.name == "HARDWARE", "hardware")
        self.dashboard.query_one("#command", Input).focus()
        self._render()
        self.flight.start()
        self.flight_timer = self.set_interval(0.05, self._read_flight)
        if self.show_splash:
            self.push_screen(Splash(self.plain))

    def on_unmount(self):
        self.flight.stopping.set()
        self.flight_timer.stop()

    async def action_quit(self):
        self.flight.stopping.set()
        await super().action_quit()

    def _read_flight(self):
        if self.flight.stopping.is_set() or not self.dashboard.query("#status"):
            return
        while True:
            try:
                kind, payload = self.flight.events.get_nowait()
            except Empty:
                break
            if kind == "view":
                self.view = payload
            elif kind == "model":
                self.model = visible_text(payload, ascii_only=self.plain)[:24]
            else:
                self._log(*payload)
        self._render()

    def _log(self, kind, message):
        # Rich Text treats model and operator strings as literal text.
        line = Text(f"{kind}  ", style="bold #ffd18a" if kind in {"Rejected", "Dispatch", "Link error"} else "#73e0ed")
        line.append(Text(visible_text(message[:3000], ascii_only=self.plain)))
        self.dashboard.query_one("#log", RichLog).write(line)

    def _render(self):
        screen = self.dashboard
        logo = "o+o" if self.plain else "▀█▀"
        separators = " | " if self.plain else "  │  "
        status = separators.join((f"{logo} DRONEPY", self.target.name, self.target.autopilot, self.model, self.view.link))
        screen.query_one("#status", Static).update(status)
        preview = self.view.preview
        token = preview.token if preview else None
        if token != self.preview_token:
            self.confirmation_sent = False
        self.preview_token = token
        if preview:
            remaining = max(0, preview.expires_at - time.monotonic())
            screen.query_one("#plan").border_title = f"Plan  {remaining:.0f}s"
            steps = "\n".join(visible_text(line, ascii_only=self.plain) for line in preview.plan.describe().splitlines())
            plan_text = f"{PREVIEW_WARNING}\n\n{request_line(preview.instruction, ascii_only=self.plain)}\n{steps}"
        else:
            screen.query_one("#plan").border_title = "Plan"
            plan_text = "Planning request..." if self.view.busy else "No plan awaiting confirmation."
        if plan_text != self._plan_text:
            screen.query_one("#plan-text", Static).update(plan_text)
            screen.query_one("#plan", VerticalScroll).scroll_home(animate=False)
            self._plan_text = plan_text
        screen.query_one("#confirm", Button).disabled = preview is None or self.confirmation_sent
        screen.query_one("#cancel", Button).disabled = preview is None and not self.view.busy
        t = self.view.telemetry
        if t is None:
            drone = "Waiting for telemetry"
        else:
            battery = f"{t.battery_percent:.0f}%" if t.battery_percent is not None else "--"
            altitude = f"{t.altitude_m:.1f}m" if t.altitude_m is not None else "--"
            arm = "ARMED" if t.armed else "Disarmed"
            drone = f"{t.mode}  {arm}  {battery}\nGPS {t.gps_fix}  Alt {altitude}  {self.view.current_step or 'Idle'}"
        screen.query_one("#drone", Static).update(drone)
        text_map = screen.query_one("#map", Static)
        text_map.update(map_text(t, self.target.settings.places, self.view.route, max(8, text_map.content_size.width),
                                 max(1, min(9, text_map.content_size.height - 2)), plain=self.plain))

    @on(Input.Submitted, "#command")
    def _submit(self, message: Input.Submitted):
        instruction = message.value
        if not instruction.strip():
            return
        self.dashboard.query_one("#command", CommandInput).remember(instruction)
        command = instruction.strip().casefold()
        if command == "confirm":
            self._log("Operator", "Use Confirm or Ctrl+Y to accept the displayed plan.")
        elif command in DIRECT_COMMANDS:
            self.action_emergency(instruction)
        elif command in {"cancel", "decline"}:
            self.action_cancel_plan()
        elif self.view.link in {"BLOCKED", "DISCONNECTED"}:
            self._log("Rejected", "No flight backend is connected.")
        else:
            self.flight.send("request", instruction)

    @on(Button.Pressed)
    def _button(self, event: Button.Pressed):
        name = event.button.id
        if name == "confirm":
            self.action_confirm_plan()
        elif name == "cancel":
            self.action_cancel_plan()
        elif name in {"stop", "land", "rtl"}:
            self.action_emergency(name)

    def action_emergency(self, action):
        if isinstance(self.screen, Splash):
            self.screen.dismiss()
        if self.view.link in {"BLOCKED", "DISCONNECTED"}:
            self._log("Rejected", "No flight backend is connected.")
            return
        self.confirmation_sent = True
        self.flight.send("emergency", action)

    def action_confirm_plan(self):
        if isinstance(self.screen, Splash):
            self.screen.dismiss()
            return
        if self.screen is self.dashboard and self.preview_token is not None and not self.confirmation_sent:
            self.confirmation_sent = True
            self.flight.send("confirm", self.preview_token)

    def action_cancel_plan(self):
        if isinstance(self.screen, Splash):
            self.screen.dismiss()
            return
        self.confirmation_sent = True
        self.flight.send("cancel")


def run_tui(argv):
    parser = argparse.ArgumentParser(prog="python -m dronepy tui", description="DronePy simulator operator interface")
    parser.add_argument("--target", type=str.lower, choices=("mock", "sitl", "airsim", "hardware"))
    parser.add_argument("--flight-config", help="Existing simulator configuration JSON")
    parser.add_argument("--places", help="Saved-places JSON override for MOCK")
    parser.add_argument("--slm-port", type=int, help="Loopback llama.cpp server for MOCK")
    parser.add_argument("--ascii", action="store_true", help="Use ASCII artwork without rotor animation")
    parser.add_argument("--no-splash", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.flight_config:
            config = SimulatorConfig.load(args.flight_config)
            target_name = "airsim" if config.backend == "airsim" else "sitl"
            if args.target not in {None, target_name} or args.places or args.slm_port is not None:
                parser.error("--flight-config supplies simulator settings and selects the matching target")
            autopilot = {"airsim": "SimpleFlight", "ardupilot": "ArduCopter", "px4": "PX4"}[config.backend]
            target = Target(target_name.upper(), autopilot, _model_label(config.slm_port), config.connect,
                            FlightSettings.load(config.places), config.slm_port)
        elif args.target in {"sitl", "airsim"}:
            parser.error("SITL and AIRSIM require --flight-config")
        elif args.target == "hardware":
            if args.places or args.slm_port is not None:
                parser.error("HARDWARE has no flight backend")
            target = Target("HARDWARE", "Unsupported", "Rules", None, mock_settings())
        else:
            if args.slm_port is not None and not 1024 <= args.slm_port <= 65535:
                parser.error("--slm-port must be between 1024 and 65535")
            settings = FlightSettings.load(args.places) if args.places else mock_settings()
            target = Target("MOCK", "Mock autopilot", _model_label(args.slm_port), MockFlightBackend, settings, args.slm_port)
    except FlightRejected as exc:
        parser.error(str(exc))
    plain = args.ascii or "NO_COLOR" in os.environ or os.environ.get("TERM") in {"dumb", "cons25", "vt100"}
    try:
        "▀█·".encode(sys.stdout.encoding or "ascii")
    except UnicodeEncodeError:
        plain = True
    if plain:
        os.environ.setdefault("NO_COLOR", "1")
    app = DroneTUI(target, plain=plain, splash=not args.no_splash)
    try:
        app.run()
    finally:
        app.flight.stopping.set()
        if app.flight.thread.ident is not None:
            app.flight.thread.join(timeout=5)


def _model_label(port):
    return f"llama.cpp :{port}" if port is not None else "Rules only"
