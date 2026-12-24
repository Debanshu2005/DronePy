"""Grounded commands and schema-constrained model fallback for preview."""

import json
import re
from urllib.request import ProxyHandler, Request, build_opener

from ..flight.command_handler import (
    DIRECT_COMMANDS, FUNCTION_SCHEMAS, FlightRejected, FunctionCall, parse_function_calls, unique_object,
)


def output_schema(places, areas, *, include_takeoff=True):
    variants = []
    for name, schema in FUNCTION_SCHEMAS.items():
        if name == "takeoff" and not include_takeoff:
            continue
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
_SEQUENCE = re.compile(r"\s*[,;]\s*then\s+|\s+(?:and then|then)\s+|\s*;\s*")
_WAIT_FOR_CUE = re.compile(
    r"\b(?:wait(?:ing)?|await(?:ing)?|delay(?:ed|ing)?|cues?)\b"
    r"|\b(?:on|at|for|pending)\s+(?:(?:the|my|your|our|a|an|next|first|second)\s+)*"
    r"(?:go[- ]ahead|green light|clearance|signal|command|word|whistle|bell|permission|authorization)\b"
)
_LOW_LEVEL_CONTROL = re.compile(r"\b(?:motors?|rotors?|propellers?|actuators?|throttle|rpm|pwm|escs?)\b")
_MODEL_SEPARATOR = re.compile(
    r"\s*[,;]\s*(?:(?:and\s+)?(?:then|next|finally)\s+|and\s+)?"
    r"|\s+(?:and(?:\s+(?:then|next|finally))?|then|followed by)\s+|\.\s+"
)
_MODEL_GOTO = (rf"(?:{_GOTO}|make (?:a|the) flight to|bring (?:the (?:drone|aircraft)|it) to|"
               r"i (?:want|need) (?:the (?:drone|aircraft)|it) to end up at)")
_MODEL_SURVEY = (rf"(?:{_SURVEY}|(?:begin|start|commence|conduct|run|perform|fly) (?:a|the) "
                 r"(?:(?:saved|stored|planned) )?survey (?:at|over|of|for))")
_LAUNCH_LOCATION = re.compile(r"\b(?:launch|take[ -]?off) (?:point|pad|position|site|spot|location)\b"
                              r"|\b(?:return[- ]to[- ]|back to (?:the )?)launch\b")
_TAKEOFF_OR_ALTITUDE = re.compile(
    r"\b(?:take[ -]?off|tak(?:ing|e|es|en) off|took off|launch(?:ing|ed)?|lift[ -]?off|lifting off|"
    r"airborne|climb(?:ing)?|ascend(?:ing)?|rise|altitude|height)\b|\b" + _ALTITUDE + r"\b"
)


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


def _model_segments(text, labels):
    # A connector inside a saved name is part of the name, not a new action.
    names = sorted({label.casefold() for label in labels}, key=lambda label: (-len(label), label))
    name_pattern = r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)"
    name_spans = [match.span() for match in re.finditer(name_pattern, text)] if names else []
    offset = 0
    for match in _MODEL_SEPARATOR.finditer(text):
        if any(start < match.end() and end > match.start() for start, end in name_spans):
            continue
        yield text[offset:match.start()]
        offset = match.end()
    yield text[offset:]


def grounded_calls(instruction, places, areas, *, aliases=None, paraphrases=False, model_coverage=False):
    """Accept the subset that can be independently tied to complete user phrases."""
    source = instruction.strip().casefold().replace("’", "'")
    if not source or len(source) > 1000 or "?" in source:
        return ()
    aliases = aliases or {}
    source = source.rstrip(".!")
    if model_coverage:
        labels = (*places, *areas, *aliases.get("places", {}), *aliases.get("areas", {}))
        segments = tuple(_model_segments(source, labels))
    else:
        segments = _SEQUENCE.split(source)
    if not 1 <= len(segments) <= 8:
        return ()
    result = []
    goto, survey = (_MODEL_GOTO, _MODEL_SURVEY) if model_coverage else (_GOTO, _SURVEY)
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
        elif match := re.fullmatch(goto + r" (.+)", text):
            name = _saved_name(match[1], places, aliases.get("places", {}))
            if name is None:
                return ()
            result.append(FunctionCall("goto_place", name))
        elif match := re.fullmatch(survey + r" (.+)", text):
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

    def propose(self, instruction, *, non_takeoff=False):
        prompt = build_function_prompt(instruction, self.places, self.areas)
        if self.aliases:
            prompt = f"Saved aliases (alias to canonical name): {json.dumps(self.aliases)}\n" + prompt
        schema = self.schema
        if non_takeoff:
            prompt = ("Takeoff and altitude changes are unavailable for this request. "
                      "If any requested action is unavailable, reject the entire request.\n" + prompt)
            schema = output_schema(self.places, self.areas, include_takeoff=False)
        return self.completion(prompt, schema)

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

    def select(self, instruction, propose=None, *, allow_unparsed_non_takeoff=False):
        screen_instruction(instruction)
        if allow_unparsed_non_takeoff:
            text = instruction.casefold()
            if _WAIT_FOR_CUE.search(text):
                raise FlightRejected("Waiting and cue-triggered flight instructions are rejected")
            if _LOW_LEVEL_CONTROL.search(text):
                raise FlightRejected("Low-level motor and throttle controls are unsupported")
        calls = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases)
        if calls:
            return self.validate(calls), "grounded"
        requested = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases, paraphrases=True)
        if not requested:
            if allow_unparsed_non_takeoff and (self.completion is not None or propose is not None):
                return self._select_unparsed_non_takeoff(instruction, propose or self.propose), "model"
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

    def _select_unparsed_non_takeoff(self, instruction, propose):
        text = instruction.strip().casefold()
        if _TAKEOFF_OR_ALTITUDE.search(_LAUNCH_LOCATION.sub("", text)):
            raise FlightRejected("Takeoff and altitude require a complete instruction the rules can parse")
        requested = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases, paraphrases=True,
                                   model_coverage=True)
        if not requested:
            raise FlightRejected("Every part of the instruction must map to one supported call with saved destinations")
        proposal = self.validate(decode_response(propose(instruction, non_takeoff=True)))
        if any(call.name == "takeoff" for call in proposal):
            raise FlightRejected("The model cannot propose an unparsed takeoff")
        if len(proposal) != len(requested):
            raise FlightRejected("Model proposal does not cover every explicit step")
        if proposal != requested:
            raise FlightRejected("Model proposal changes a recognized step or saved destination")
        return requested

    def __call__(self, instruction):
        calls, _ = self.select(instruction)
        return json.dumps(calls_json(calls))


def route_without_flight(planner, instruction):
    direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
    if direct:
        return (FunctionCall(direct),)
    calls, _ = planner.select(instruction)
    return calls
