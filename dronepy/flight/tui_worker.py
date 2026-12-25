"""Own the flight session and all controller I/O on a background thread."""

import json
from dataclasses import dataclass, replace
from itertools import count
from queue import Empty, PriorityQueue, SimpleQueue
from threading import Event, Thread
from typing import Callable
from urllib.request import ProxyHandler, build_opener

from .command_handler import FlightRejected
from .flight_manager import FlightSettings, Point, Telemetry
from .session import FlightSession, PendingPreview


@dataclass(frozen=True)
class Target:
    name: str
    autopilot: str
    model: str
    connect: Callable | None
    settings: FlightSettings
    slm_port: int | None = None


@dataclass(frozen=True)
class FlightView:
    link: str
    telemetry: Telemetry | None = None
    preview: PendingPreview | None = None
    current_step: str = ""
    route: tuple[Point, ...] = ()
    busy: bool = False


class LoggedBackend:
    """Record dispatch attempts and replies around the existing backend."""

    def __init__(self, backend, log):
        self.backend = backend
        self.log = log

    def __getattr__(self, name):
        return getattr(self.backend, name)

    @property
    def heartbeat_enabled(self):
        return self.backend.heartbeat_enabled

    @heartbeat_enabled.setter
    def heartbeat_enabled(self, enabled):
        self.backend.heartbeat_enabled = enabled

    def command(self, step):
        self.log("Dispatch", step.action.upper())
        accepted = self.backend.command(step)
        message = "accepted" if accepted else getattr(self.backend, "last_error", "") or "unacknowledged"
        self.log("Reply", f"{step.action.upper()} {message}")
        return accepted


class FlightWorker:
    def __init__(self, target, *, completion=None, preview_seconds=30):
        self.target = target
        self.completion = completion
        self.preview_seconds = preview_seconds
        self.events = SimpleQueue()
        self.commands = PriorityQueue()
        self._sequence = count()
        self.stopping = Event()
        self.thread = Thread(target=self._run, name="dronepy-flight", daemon=True)

    def send(self, kind, value=None):
        self.commands.put((0 if kind == "emergency" else 1, next(self._sequence), kind, value))

    def start(self):
        self.thread.start()
        if self.target.slm_port is not None:
            Thread(target=self._identify_model, name="dronepy-model-info", daemon=True).start()

    def _identify_model(self):
        url = f"http://127.0.0.1:{self.target.slm_port}/v1/models"
        try:
            with build_opener(ProxyHandler({})).open(url, timeout=2) as response:
                model_id = json.loads(response.read(32768))["data"][0]["id"]
            if isinstance(model_id, str) and model_id.strip():
                self.events.put(("model", model_id.replace("\\", "/").rsplit("/", 1)[-1]))
        except (OSError, KeyError, ValueError, IndexError, TypeError):
            # The flight session already displays the configured endpoint.
            return

    def log(self, kind, message):
        self.events.put(("log", (kind, str(message))))

    def _run(self):
        adapter = None
        if self.target.connect is None:
            self.events.put(("view", FlightView("BLOCKED")))
            self.log("Link", "Hardware has no flight-session backend.")
            return
        try:
            adapter = LoggedBackend(self.target.connect(), self.log)
            session = FlightSession(adapter, self.target.settings, slm_port=self.target.slm_port,
                                    completion=self.completion, preview_seconds=self.preview_seconds,
                                    report=lambda note: self.log("Flight", note), trace=self.log)
            self.log("Link", f"{self.target.autopilot} connected")
            cutoff = -1
            while not self.stopping.is_set():
                try:
                    _, sequence, kind, value = self.commands.get(timeout=0.05)
                except Empty:
                    kind = None
                if self.stopping.is_set():
                    return
                if kind is not None and sequence > cutoff:
                    if kind == "emergency":
                        cutoff = sequence
                    try:
                        if kind == "confirm":
                            session.confirm(value)
                        elif kind == "cancel":
                            session.cancel()
                        else:
                            session.submit(value)
                    except FlightRejected as exc:
                        self.log("Rejected", exc)
                session.tick()
                self.events.put(("view", self._view(session)))
        except Exception as exc:
            self.log("Link error", exc)
            self.events.put(("view", FlightView("DISCONNECTED")))
        finally:
            if adapter is not None:
                adapter.close()

    @staticmethod
    def _view(session):
        manager = session.manager
        adapter = manager.adapter
        t = adapter.telemetry
        telemetry = replace(t, received=t.received.copy())
        link = "LINKED" if t.fresh(session.clock(), "heartbeat") else "STALE"
        if not adapter.heartbeat_enabled:
            link = "FAILSAFE"
        active = manager.active
        steps = session.preview.plan.steps if session.preview else ((active,) if active else ()) + tuple(manager.remaining)
        route = tuple(step.point for step in steps if step.point is not None)
        if t.home is not None and (manager.recovery == "rtl" or any(step.action == "rtl" for step in steps)):
            route += (t.home,)
        current = manager.recovery or (active.action if active else "")
        return FlightView(link, telemetry, session.preview, current, route, session.busy)
