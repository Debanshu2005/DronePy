"""Schema-constrained LLM planning with independent command grounding."""

import json
import re
from urllib.request import ProxyHandler, Request, build_opener

from ..flight.command_handler import (
    DIRECT_COMMANDS, FUNCTION_SCHEMAS, FlightRejected, FunctionCall, parse_function_calls, unique_object,
)


def output_schema(places, areas):
    variants = []
    for name, schema in FUNCTION_SCHEMAS.items():
        arguments = json.loads(json.dumps(schema))
        if name in {"goto_place", "survey_area"}:
            key, values = ("place", places) if name == "goto_place" else ("area", areas)
            if not values:
                continue
            arguments["properties"][key] = {"type": "string", "enum": sorted(values)}
        variants.append({"type": "object", "required": ["name", "arguments"], "additionalProperties": False,
                         "properties": {"name": {"const": name}, "arguments": arguments}})
    return {"type": "object", "required": ["calls"], "additionalProperties": False,
            "properties": {"calls": {"type": "array", "minItems": 0, "maxItems": 8, "items": {"oneOf": variants}}}}


def build_function_prompt(instruction, places, areas):
    names = json.dumps({"places": sorted(places), "areas": sorted(areas)}, separators=(",", ":"))
    return (
        "Translate the pilot request into JSON {\"calls\":[{\"name\":\"...\",\"arguments\":{}}]}.\n"
        "Functions: takeoff (optional altitude_m), goto_place (place), survey_area (area), hold, rtl, land.\n"
        "Named destinations must be in the lists below. Survey means a flight pattern. "
        "Convert feet to meters at 0.3048 m/ft, rounded to four decimals. Preserve the order of instructions.\n"
        "Return {\"calls\":[]} for negations, questions, conditions, unknown places, ambiguous or unsupported requests. "
        "Reject the whole request if any part is unsupported. Use only the requested actions.\n"
        f"Saved lists: {names}\nPilot request: {json.dumps(instruction, ensure_ascii=False)}\nJSON:"
    )


def decode_response(payload):
    if not isinstance(payload, str) or len(payload) > 8192:
        raise FlightRejected("Invalid function planner response")
    try:
        data = json.loads(payload, object_pairs_hook=unique_object)
    except (ValueError, RecursionError) as exc:
        raise FlightRejected("Invalid function planner JSON") from exc
    return () if data == {"calls": []} else parse_function_calls(payload)


def calls_json(calls):
    keys = {"takeoff": "altitude_m", "goto_place": "place", "survey_area": "area"}
    return {"calls": [{"name": call.name, "arguments": {} if call.argument is None else {keys[call.name]: call.argument}}
                      for call in calls]}


_TAKEOFF = r"(?:take\s?off|launch|lift off|get airborne|take flight)"
_ALTITUDE = r"([0-9]+(?:\.[0-9]+)?)\s*(meters?|metres?|m|feet|foot|ft)"
_GOTO = r"(?:go(?: straight| directly| over)? to|fly(?: directly| over)? to|navigate(?: over)? to|head(?: straight)? to|travel(?: directly)? to|move to|visit|proceed to|set course for|make for)"
_SURVEY = r"(?:survey(?: all of| across| the full)?|run (?:a|the) survey (?:at|over|for)|fly (?:the survey pattern|survey passes) (?:over|at))"


def grounded_calls(instruction, places, areas):
    """Accept the subset that can be independently tied to complete user phrases."""
    source = instruction.strip().casefold().replace("’", "'")
    if not source or len(source) > 1000 or "?" in source:
        return ()
    segments = re.split(r"\s*[,;]\s*then\s+|\s+(?:and then|then)\s+", source.rstrip(".!"))
    if not 1 <= len(segments) <= 8:
        return ()
    result = []
    for segment in segments:
        text = re.sub(r"^(?:please |i want you to |i need you to )", "", segment.strip())
        if re.fullmatch(_TAKEOFF + r"(?: now)?", text):
            result.append(FunctionCall("takeoff"))
        elif match := re.fullmatch(_TAKEOFF + r"\s*(?:to(?: exactly| an altitude of)? |at |:\s*)" + _ALTITUDE
                                    + r"(?: above (?:home|the launch point))?", text):
            value = float(match[1]) * (0.3048 if match[2] in {"ft", "feet", "foot"} else 1)
            if not 2 <= value <= 120:
                return ()
            result.append(FunctionCall("takeoff", round(value, 4)))
        elif match := re.fullmatch(_GOTO + r" (.+)", text):
            name = _saved_name(match[1], places)
            if name is None:
                return ()
            result.append(FunctionCall("goto_place", name))
        elif match := re.fullmatch(_SURVEY + r" (.+)", text):
            name = _saved_name(match[1], areas)
            if name is None:
                return ()
            result.append(FunctionCall("survey_area", name))
        elif re.fullmatch(r"hold(?: position| this spot)?|hover(?: here| in place)?|stay right here|remain at this position|maintain your current position", text):
            result.append(FunctionCall("hold"))
        elif re.fullmatch(r"(?:return (?:to launch|home)|go back to (?:launch|the launch point)|initiate return to launch)(?: now)?", text):
            result.append(FunctionCall("rtl"))
        elif re.fullmatch(r"land(?: now| here| the drone| at your current position)?|touch down(?: here)?|begin the landing", text):
            result.append(FunctionCall("land"))
        else:
            return ()
    if any(call.name == "takeoff" for call in result[1:]) or any(call.name in {"hold", "rtl", "land"} for call in result[:-1]):
        return ()
    return tuple(result)


def _saved_name(text, names):
    matches = [name for name in names if text in (name.casefold(), f"the {name.casefold()}")]
    return matches[0] if len(matches) == 1 else None


class LlamaServerCompletion:
    """Call a local llama.cpp server without credentials, proxies, or flight access."""

    def __init__(self, port=8080, timeout=30):
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError("Invalid loopback llama.cpp port")
        self.url = f"http://127.0.0.1:{port}/completion"
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}))

    def __call__(self, prompt, schema):
        request = Request(self.url, json.dumps({"prompt": prompt, "json_schema": schema, "n_predict": 160,
                                                "temperature": 0, "seed": 1, "cache_prompt": True}).encode(),
                          {"Content-Type": "application/json"})
        with self.opener.open(request, timeout=self.timeout) as response:
            return json.loads(response.read(32768))["content"]


class FunctionPlanner:
    def __init__(self, completion, places, areas):
        self.completion = completion
        self.places, self.areas = tuple(places), tuple(areas)
        self.schema = output_schema(self.places, self.areas)

    def propose(self, instruction):
        return self.completion(build_function_prompt(instruction, self.places, self.areas), self.schema)

    def validate(self, instruction, payload):
        calls = decode_response(payload)
        if not calls or calls != grounded_calls(instruction, self.places, self.areas):
            raise FlightRejected("Planner output is unclear, unsupported or does not match the request")
        return calls

    def __call__(self, instruction):
        return json.dumps(calls_json(self.validate(instruction, self.propose(instruction))))


def route_without_flight(planner, instruction):
    direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
    if direct:
        return (FunctionCall(direct),)
    return planner.validate(instruction, planner.propose(instruction))
