"""Grounded commands and schema-constrained model fallback for preview."""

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
        if name == "takeoff":
            arguments["properties"] = {}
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
        "Functions: takeoff (empty arguments), goto_place (place), survey_area (area), hold, rtl, land.\n"
        "Named destinations must be in the lists below. Survey means a flight pattern. "
        "Never provide altitude or units. The application reads those itself. Preserve the order of instructions.\n"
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
_ALTITUDE = r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*(meters?|metres?|m|feet|foot|ft)"
_GOTO = r"(?:go(?: straight| directly| over)? to|fly(?: directly| over)? to|navigate(?: over)? to|head(?: straight)? to|travel(?: directly)? to|move to|visit|proceed to|set course for|make for)"
_SURVEY = r"(?:survey(?: all of| across| the full)?|run (?:a|the) survey (?:at|over|for)|fly (?:the survey pattern|survey passes) (?:over|at))"

_NEGATION = re.compile(r"\b(?:no|not|never|neither|nor|without|avoid|refrain|cancel|skip|stand down|hold off)\b|\b\w+n['’]t\b|\b(?:dont|cant|cannot|wont)\b")
_QUESTION = re.compile(r"(?:^|[.!,:;]\s*)\b(?:can|could|would|should|will|shall|may|is|are|do|does|did|"
                       r"what|why|when|where|who|whom|whose|which|how)\b|\b(?:wonder|tell me whether)\b")
_CONDITION = re.compile(r"\b(?:if|unless|until|whenever|once|when|wherever|provided|assuming|whether|otherwise|"
                        r"before|after|while|tomorrow|every|in case|as long as|as soon as|on condition|only|"
                        r"barring|depending on|subject to|in the event|except)\b")
_SCHEDULE = re.compile(r"^(?:at|on|upon)\b|\b(?:at|on)\s+(?:(?:the|my|your|next|first|second)\s+)+(?:signal|cue|whistle|count|bell)\b")


def screen_instruction(instruction):
    text = instruction.strip().casefold().replace("’", "'")
    if not text or len(text) > 1000 or any(ord(char) < 32 for char in text):
        raise FlightRejected("Enter one complete flight instruction")
    # A polite prefix does not turn an indirect question into an instruction.
    query = re.sub(r"^please[ ,]+", "", text)
    if "?" in text or _QUESTION.search(query):
        raise FlightRejected("Questions cannot be used as flight instructions")
    if _NEGATION.search(text):
        raise FlightRejected("Negated flight instructions are rejected")
    if _CONDITION.search(text) or _SCHEDULE.search(query):
        raise FlightRejected("Conditional or scheduled flight instructions are rejected")


def grounded_calls(instruction, places, areas, *, aliases=None, paraphrases=False):
    """Accept the subset that can be independently tied to complete user phrases."""
    source = instruction.strip().casefold().replace("’", "'")
    if not source or len(source) > 1000 or "?" in source:
        return ()
    segments = re.split(r"\s*[,;]\s*then\s+|\s+(?:and then|then)\s+|\s*;\s*", source.rstrip(".!"))
    if not 1 <= len(segments) <= 8:
        return ()
    result = []
    aliases = aliases or {}
    for segment in segments:
        text = re.sub(r"^(?:please |i want you to |i need you to )", "", segment.strip())
        if re.fullmatch(_TAKEOFF + r"(?: now)?", text):
            result.append(FunctionCall("takeoff"))
        elif match := re.fullmatch(_TAKEOFF + r"(?: now)?\s*(?:to(?: exactly| an altitude of)? |at |:\s*|and (?:climb to|reach) )" + _ALTITUDE
                                    + r"(?: above (?:home|the launch point))?", text):
            value = float(match[1]) * (0.3048 if match[2] in {"ft", "feet", "foot"} else 1)
            if not 2 <= value <= 120:
                raise FlightRejected("Requested takeoff altitude is outside supported limits")
            result.append(FunctionCall("takeoff", round(value, 4)))
        elif match := re.fullmatch(_GOTO + r" (.+)", text):
            name = _saved_name(match[1], places, aliases.get("places", {}))
            if name is None:
                return ()
            result.append(FunctionCall("goto_place", name))
        elif match := re.fullmatch(_SURVEY + r" (.+)", text):
            name = _saved_name(match[1], areas, aliases.get("areas", {}))
            if name is None:
                return ()
            result.append(FunctionCall("survey_area", name))
        elif re.fullmatch(r"hold(?: position| this spot)?|hover(?: here| in place)?|stay right here|remain at this position|maintain your current position", text):
            result.append(FunctionCall("hold"))
        elif re.fullmatch(r"(?:return (?:to launch|home)|go back to (?:launch|the launch point)|initiate return to launch)(?: now)?", text):
            result.append(FunctionCall("rtl"))
        elif re.fullmatch(r"land(?: now| here| the drone| at your current position)?|touch down(?: here)?|begin the landing", text):
            result.append(FunctionCall("land"))
        elif paraphrases and (match := re.fullmatch(r"make (.+) (?:your|the) next destination|reposition (?:by|at) (.+)", text)):
            name = _saved_name(match[1] or match[2], places, aliases.get("places", {}))
            if name is None:
                return ()
            result.append(FunctionCall("goto_place", name))
        elif paraphrases and (match := re.fullmatch(r"begin the (.+) survey|perform an aerial survey of (.+)", text)):
            name = _saved_name(match[1] or match[2], areas, aliases.get("areas", {}))
            if name is None:
                return ()
            result.append(FunctionCall("survey_area", name))
        else:
            return ()
    if any(call.name == "takeoff" for call in result[1:]) or any(call.name in {"hold", "rtl", "land"} for call in result[:-1]):
        return ()
    return tuple(result)


def _saved_name(text, names, aliases):
    labels = [(name, name) for name in names] + list(aliases.items())
    matches = {name for label, name in labels if name in names and text in (label.casefold(), f"the {label.casefold()}")}
    return next(iter(matches)) if len(matches) == 1 else None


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
    def __init__(self, completion, places, areas, max_altitude_m=120, aliases=None):
        self.completion = completion
        self.places, self.areas = tuple(places), tuple(areas)
        self.schema = output_schema(self.places, self.areas)
        self.max_altitude_m = max_altitude_m
        self.aliases = aliases or {}

    def propose(self, instruction):
        prompt = build_function_prompt(instruction, self.places, self.areas)
        if self.aliases:
            prompt = f"Saved aliases (alias to canonical name): {json.dumps(self.aliases)}\n" + prompt
        return self.completion(prompt, self.schema)

    def validate(self, calls):
        if not calls:
            raise FlightRejected("The planner returned no supported flight plan")
        for call in calls:
            if call.name == "goto_place" and call.argument not in self.places:
                raise FlightRejected(f"Unknown saved place: {call.argument}")
            if call.name == "survey_area" and call.argument not in self.areas:
                raise FlightRejected(f"Unknown saved area: {call.argument}")
            if call.name == "takeoff" and call.argument is not None and not 2 <= call.argument <= self.max_altitude_m:
                raise FlightRejected("Takeoff altitude is outside configured limits")
        return calls

    def select(self, instruction, propose=None):
        screen_instruction(instruction)
        calls = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases)
        if calls:
            return self.validate(calls), "grounded"
        requested = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases, paraphrases=True)
        if not requested:
            raise FlightRejected("Some wording is unsupported or an altitude is ambiguous. Restate the complete request.")
        requested = self.validate(requested)
        if self.completion is None and propose is None:
            return requested, "grounded"
        proposal = decode_response((propose or self.propose)(instruction))
        if any(call.name == "takeoff" and call.argument is not None for call in proposal):
            raise FlightRejected("The model cannot supply altitude")
        comparable = tuple(FunctionCall(call.name) if call.name == "takeoff" else call for call in requested)
        if proposal != comparable:
            raise FlightRejected("Model proposal does not cover the complete instruction")
        return requested, "model"

    def __call__(self, instruction):
        calls, _ = self.select(instruction)
        return json.dumps(calls_json(calls))


def route_without_flight(planner, instruction):
    direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
    if direct:
        return (FunctionCall(direct),)
    calls, _ = planner.select(instruction)
    return calls
