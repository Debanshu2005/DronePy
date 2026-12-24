"""Strict boundary between a planner and the single-vehicle flight manager."""

import json
import math
import re
from dataclasses import dataclass


class FlightRejected(ValueError):
    pass


def object_schema(properties=None, required=()):
    return {
        "type": "object",
        "properties": properties or {},
        "required": list(required),
        "additionalProperties": False,
    }


NAME = {"type": "string", "minLength": 1, "maxLength": 80}
ALTITUDE = {"type": "number", "exclusiveMinimum": 0, "maximum": 120}
RELATIVE_DIRECTIONS = ("forward", "backward", "left", "right", "up", "down")
RELATIVE_DISTANCE = {"type": "number", "minimum": 0.5, "maximum": 50}
FUNCTION_SCHEMAS = {
    "takeoff": object_schema({"altitude_m": ALTITUDE}),
    "goto_place": object_schema({"place": NAME}, ("place",)),
    "survey_area": object_schema({"area": NAME}, ("area",)),
    "move_relative": object_schema({"direction": {"type": "string", "enum": list(RELATIVE_DIRECTIONS)},
                                    "distance_m": RELATIVE_DISTANCE}, ("direction", "distance_m")),
    "hold": object_schema(),
    "rtl": object_schema(),
    "land": object_schema(),
}
DIRECT_COMMANDS = {"stop": "hold", "land": "land", "rtl": "rtl", "go back home": "rtl", "come back": "rtl"}


@dataclass(frozen=True)
class RelativeMove:
    direction: str
    distance_m: float


@dataclass(frozen=True)
class FunctionCall:
    name: str
    argument: str | float | RelativeMove | None = None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FlightRejected(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def parse_function_calls(payload: str) -> tuple[FunctionCall, ...]:
    if not isinstance(payload, str) or len(payload) > 8192:
        raise FlightRejected("Invalid planner response")
    try:
        document = json.loads(payload, object_pairs_hook=unique_object)
    except (ValueError, RecursionError) as exc:
        raise FlightRejected("Invalid planner JSON") from exc
    if type(document) is not dict or set(document) != {"calls"}:
        raise FlightRejected("Expected an object with a calls array")
    entries = document["calls"]
    if type(entries) is not list or not 1 <= len(entries) <= 8:
        raise FlightRejected("Expected one to eight registered function calls")
    calls = []
    for entry in entries:
        if type(entry) is not dict or set(entry) != {"name", "arguments"}:
            raise FlightRejected("Malformed function call")
        name, arguments = entry["name"], entry["arguments"]
        if not isinstance(name, str) or name not in FUNCTION_SCHEMAS or type(arguments) is not dict:
            raise FlightRejected("Unknown function or malformed arguments")
        schema = FUNCTION_SCHEMAS[name]
        if arguments.keys() - schema["properties"].keys() or set(schema["required"]) - arguments.keys():
            raise FlightRejected(f"Invalid arguments for {name}")
        for key, value in arguments.items():
            rules = schema["properties"][key]
            if "enum" in rules:
                valid = isinstance(value, str) and value in rules["enum"]
            elif rules["type"] == "string":
                valid = isinstance(value, str) and value == value.strip() and 1 <= len(value) <= rules["maxLength"]
            elif "minimum" in rules:
                valid = type(value) in (int, float) and rules["minimum"] <= value <= rules["maximum"]
            else:
                valid = type(value) in (int, float) and rules["exclusiveMinimum"] < value <= rules["maximum"]
            if not valid:
                raise FlightRejected(f"Invalid {key} for {name}")
        argument = RelativeMove(**arguments) if name == "move_relative" else next(iter(arguments.values()), None)
        calls.append(FunctionCall(name, argument))
    return tuple(calls)


def simulation_planner(instruction: str) -> str:
    """Small deterministic command grammar until the model is added in Stage 3."""
    text = instruction.strip()
    from ..planner.function_calls import calls_json, relative_move

    if move := relative_move(text.casefold().rstrip(".!")):
        return json.dumps(calls_json((move,)))
    if match := re.fullmatch(r"take\s?off(?: to ([0-9]+(?:\.[0-9]+)?) m)?", text, re.IGNORECASE):
        altitude = float(match[1]) if match[1] else None
        if altitude is not None and not math.isfinite(altitude):
            raise FlightRejected("Invalid altitude")
        name, arguments = "takeoff", {"altitude_m": altitude} if altitude is not None else {}
    elif match := re.fullmatch(r"go to (.+)", text, re.IGNORECASE):
        name, arguments = "goto_place", {"place": match[1]}
    elif match := re.fullmatch(r"survey (.+)", text, re.IGNORECASE):
        name, arguments = "survey_area", {"area": match[1]}
    elif text.casefold() == "hold":
        name, arguments = "hold", {}
    else:
        raise FlightRejected("Unsupported or unclear instruction")
    return json.dumps({"calls": [{"name": name, "arguments": arguments}]})


class CommandHandler:
    def __init__(self, manager, planner=simulation_planner):
        self.manager = manager
        self.planner = planner
        self.pending = None

    def submit(self, instruction: str):
        direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
        if direct is not None:
            self.pending = None
            return self.manager.interrupt(direct)
        self.pending = None
        return self.accept_planner_output(self.planner(instruction))

    def accept_planner_output(self, payload):
        self.pending = None
        calls = parse_function_calls(payload)
        self.pending = self.manager.prepare(calls)
        return self.pending

    def confirm(self):
        plan, self.pending = self.pending, None
        if plan is None:
            raise FlightRejected("No plan pending confirmation")
        self.manager.start(plan)

    def decline(self):
        self.pending = None
