"""Shared operator session for the simulator CLI and Textual front end."""

import json
import time
from dataclasses import dataclass
from queue import Empty, SimpleQueue
from threading import Thread

from ..planner.function_calls import FunctionPlanner, LlamaServerCompletion, calls_json
from .command_handler import DIRECT_COMMANDS, CommandHandler, FlightRejected
from .flight_manager import FlightManager, FlightPlan


@dataclass(frozen=True)
class PendingPreview:
    token: int
    instruction: str
    plan: FlightPlan
    source: str
    expires_at: float | None


class FlightSession:
    """Keep flight state on one owner thread and run inference independently."""

    def __init__(self, adapter, settings, *, slm_port=None, completion=None, preview_seconds=None,
                 report=print, trace=None, clock=time.monotonic):
        self.manager = FlightManager(adapter, settings, clock=clock, report=report)
        self.handler = CommandHandler(self.manager)
        self.report = report
        self.trace = trace
        self.clock = clock
        self.preview_seconds = preview_seconds
        self.preview = None
        self.busy = False
        self._generation = 0
        self._results = SimpleQueue()
        completion = LlamaServerCompletion(slm_port) if completion is None and slm_port is not None else completion

        def observed_completion(prompt, schema):
            response = completion(prompt, schema)
            if trace is not None:
                trace("Model proposal", response)
            return response

        self.planner = FunctionPlanner(observed_completion if completion is not None else None, settings.places,
                                      settings.areas, settings.max_altitude_m, settings.aliases)

    def submit(self, instruction):
        if self.trace is not None:
            self.trace("Request", instruction)
        self._discard_preview()
        if instruction.strip().casefold() in DIRECT_COMMANDS:
            reply = self.handler.submit(instruction)
            self.report(reply)
            return
        if self.busy:
            raise FlightRejected("The planner is still processing a request")
        self.busy = True
        Thread(target=self._infer, args=(instruction, self._generation), daemon=True).start()

    def _infer(self, instruction, token):
        try:
            calls, source = self.planner.select(instruction, allow_unparsed_non_takeoff=True)
            self._results.put((token, instruction, calls_json(calls), source, None))
        except Exception as exc:
            self._results.put((token, instruction, None, None, str(exc)))

    def _discard_preview(self):
        self._generation += 1
        self.preview = None
        self.handler.decline()

    def cancel(self):
        self._discard_preview()
        self.report("Plan declined")

    def _expire(self):
        if self.preview is not None and self.preview.expires_at is not None and self.clock() >= self.preview.expires_at:
            self._discard_preview()
            self.report("Preview expired. Request a new preview.")

    def confirm(self, token):
        self._expire()
        if self.preview is None or self.preview.token != token:
            raise FlightRejected("No matching plan pending confirmation")
        self.preview = None
        self.handler.confirm()

    def tick(self):
        self.manager.tick()
        self._expire()
        try:
            token, instruction, payload, source, error = self._results.get_nowait()
        except Empty:
            return
        self.busy = False
        if token != self._generation:
            return
        if error is not None:
            self.report(f"Rejected: {error}")
            return
        try:
            plan = self.handler.accept_planner_output(json.dumps(payload))
        except FlightRejected as exc:
            self.report(f"Rejected: {exc}")
            return
        deadline = None if self.preview_seconds is None else self.clock() + self.preview_seconds
        self.preview = PendingPreview(token, instruction, plan, source, deadline)
        return self.preview
