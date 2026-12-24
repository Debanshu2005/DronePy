"""Grounded commands and schema-constrained model fallback for preview."""

import json
import re
from urllib.request import ProxyHandler, Request, build_opener

from ..flight.command_handler import (
    DIRECT_COMMANDS, FUNCTION_SCHEMAS, RELATIVE_DISTANCE, FlightRejected, FunctionCall, RelativeMove,
    parse_function_calls, unique_object,
)


def output_schema(places, areas, *, include_takeoff=True):
    variants = []
    for name, schema in FUNCTION_SCHEMAS.items():
        if not include_takeoff and name in {"takeoff", "move_relative"}:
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


def build_function_prompt(instruction, places, areas, *, aliases=None, include_relative=True):
    names = json.dumps({"places": sorted(places), "areas": sorted(areas)}, separators=(",", ":"))
    alias_text = f"Saved aliases (alias to canonical name): {json.dumps(aliases, sort_keys=True)}\n" if aliases else ""
    movement = ("move_relative (direction, distance_m), " if include_relative else "")
    movement_rule = ("For relative movement, require an explicit direction and distance unit, then give the distance in metres. "
                     if include_relative else "")
    return (
        alias_text +
        "Translate the pilot request into JSON {\"calls\":[{\"name\":\"...\",\"arguments\":{}}]}.\n"
        f"Functions: takeoff (empty arguments), goto_place (place), survey_area (area), {movement}hold, rtl, land.\n"
        "Named destinations must be in the lists below. Survey means a flight pattern. "
        "Never provide takeoff altitude. The application reads it itself. "
        f"{movement_rule}Preserve the order of instructions.\n"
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
    entries = []
    for call in calls:
        if isinstance(call.argument, RelativeMove):
            arguments = {"direction": call.argument.direction, "distance_m": call.argument.distance_m}
        else:
            arguments = {} if call.argument is None else {keys[call.name]: call.argument}
        entries.append({"name": call.name, "arguments": arguments})
    return {"calls": entries}


_TAKEOFF = r"(?:take\s?off|launch|lift off|get airborne|take flight)"
_ALTITUDE = r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*(meters?|metres?|m|feet|foot|ft)"
_RELATIVE = r"(?:move|fly|go|slide|shift)\s+(?:to the\s+)?(forward|backwards?|back|left|right|up|down)"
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
_LOW_LEVEL_CONTROL = re.compile(r"\b(?:motors?|rotors?|propellers?|actuators?|throttle|rpm|pwm|escs?|yaw|pitch|roll|"
                                r"airspeed|velocity|latitude|longitude|coordinates?|acro|geofence)\b")
_MODEL_SEPARATOR = re.compile(
    r"\s*[,;]\s*(?:(?:and\s+)?(?:then|next|finally)\s+|and\s+)?|[.!]\s+"
    r"|\s+(?:and(?:\s+(?:then|next|finally))?(?!\s+(?:climb to|reach)\b)|then|subsequently|followed by|as you|or)\s+"
)
_LAUNCH_LOCATION = re.compile(r"\b(?:launch|take[ -]?off) (?:point|pad|position|site|spot|location)\b"
                              r"|\b(?:return[- ]to[- ]|back to (?:the )?)launch\b")
_TAKEOFF_OR_ALTITUDE = re.compile(
    r"\b(?:take[ -]?off|tak(?:ing|e|es|en) off|took off|launch(?:ing|ed)?|lift[ -]?off|lifting off|"
    r"airborne|(?:get|put) .+ in the air|climb(?:ing)?|ascend(?:ing)?|descend(?:ing)?|rise|altitude|height|"
    r"go (?:up|down))\b|\b" + _ALTITUDE + r"\b"
)
_RULE_TAKEOFF = r"(?:take[ -]?off|launch(?: (?:this|the) (?:aircraft|drone))?|lift[ -]?off|get airborne|take flight)"
_TAKEOFF_START = r"(?:(?:begin|start|initiate|execute|perform) (?:a |the )?|go ahead with (?:a |the )?)?"
_UNSUPPORTED_ACTION = re.compile(
    r"\b(?:photograph|photos?|pictures?|films?|film(?:ing)?|video|record(?:ing)?|capture|scan codes?|count|read|"
    r"identify|track|follow me|chase|release|drop|deliver|pick up|collect|spray|grab|open|close|unlock|"
    r"transmit|send (?:a |the )?(?:message|report)|upload|write|report|measure|inspect|map|orbit|circle|spin|turn|"
    r"rotate|switch|disable|enable|arm|disarm|override|speed|thermal|zoom|stream)\b"
)
_ACTION_SIGNALS = {
    "survey_area": re.compile(r"\b(?:survey(?:ing)?|sweep|transects?)\b"),
    "hold": re.compile(r"\b(?:hover(?:ing)?|hold(?:ing)?|stay|remain|keep (?:still|position)|freeze)\b"),
    "rtl": re.compile(r"\b(?:rtl|return[- ]to[- ]launch|return (?:home|to)|(?:return|head|come|go|fly) back|come home|go home)\b"),
    "land": re.compile(r"\b(?:land(?:ing)?|touch(?:ing)? down|touchdown|set down)\b"),
}
_NAVIGATION_SIGNAL = re.compile(r"\b(?:fly|flight|go|bring|navigate|head|reach|proceed|destination|reposition|"
                                r"move|visit|course|travel|return|come|make for|end up|send|take (?:me|it|the aircraft|the drone))\b")
_LOCAL_LANDING = re.compile(r"\b(?:at|on|near|beside|by|over)\b(?!\s+(?:(?:your|the) )?current (?:position|location)\b)")
_HOME_LOCATION = re.compile(r"\b(?:rtl|home|base|launch(?: (?:point|site|pad|position))?|"
                            r"take[ -]?off (?:point|site|pad|position)|start(?:ing)? (?:point|location)|"
                            r"where (?:you|it) (?:started|took off))(?:\s+(?:now|please))?\s*$")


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


def relative_move(text):
    if re.fullmatch(r"(?:please )?go back(?: please)?", text):
        raise FlightRejected("What do you mean by go back? Give a backward distance with units, or say go back home.")
    match = re.fullmatch(r"(?:please )?" + _RELATIVE + r"\s+(?:by\s+)?" + _ALTITUDE + r"(?: please)?", text)
    if not match:
        return None
    direction, number, unit = match.groups()
    distance = round(float(number) * (0.3048 if unit in {"ft", "feet", "foot"} else 1), 4)
    if not RELATIVE_DISTANCE["minimum"] <= distance <= RELATIVE_DISTANCE["maximum"]:
        raise FlightRejected("Relative distance must be between 0.5 and 50 metres")
    return FunctionCall("move_relative", RelativeMove("backward" if direction.startswith("back") else direction, distance))


def _label_matches(text, labels):
    names = sorted({label.casefold() for label in labels}, key=lambda label: (-len(label), label))
    if not names:
        return ()
    return tuple(re.finditer(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", text))


def _model_segments(text, labels):
    # A connector inside a saved name is part of the name, not a new action.
    name_spans = [match.span() for match in _label_matches(text, labels)]
    offset = 0
    for match in _MODEL_SEPARATOR.finditer(text):
        if any(start < match.end() and end > match.start() for start, end in name_spans):
            continue
        if match[0].strip() in {"or", "as you"}:
            raise FlightRejected("Alternative and simultaneous actions are unsupported")
        yield text[offset:match.start()].strip()
        offset = match.end()
    yield text[offset:].strip()


def grounded_calls(instruction, places, areas, *, aliases=None, paraphrases=False):
    """Accept the subset that can be independently tied to complete user phrases."""
    source = instruction.strip().casefold().replace("’", "'")
    if not source or len(source) > 1000 or "?" in source:
        return ()
    aliases = aliases or {}
    segments = _SEQUENCE.split(source.rstrip(".!"))
    if not 1 <= len(segments) <= 8:
        return ()
    result = []
    for segment in segments:
        text = re.sub(r"^(?:please |i want you to |i need you to )", "", segment.strip())
        if move := relative_move(text):
            result.append(move)
        elif re.fullmatch(_TAKEOFF + r"(?: now)?", text):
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
        elif re.fullmatch(r"(?:return (?:to launch|home)|go back (?:home|to (?:launch|the launch point))|come back|initiate return to launch)(?: now)?", text):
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


def _takeoff_rule(clause):
    text = re.sub(r"^(?:please |i (?:need|want) you to )", "", clause)
    verb = _TAKEOFF_START + _RULE_TAKEOFF + r"(?: now)?"
    if (re.fullmatch(verb, text) or
            re.fullmatch(r"(?:start|begin) (?:the )?(?:aircraft's |drone's )?takeoff sequence|"
                         r"get (?:this|the) (?:aircraft|drone) in the air", text)):
        return FunctionCall("takeoff")
    match = re.fullmatch(verb + r"\s*(?:to(?: exactly| an altitude of)? |at |and (?:climb to|reach) )" + _ALTITUDE
                         + r"(?: above (?:home|the launch point))?", text)
    if match:
        value = float(match[1]) * (0.3048 if match[2] in {"ft", "feet", "foot"} else 1)
        return FunctionCall("takeoff", round(value, 4))
    return None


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
        prompt = build_function_prompt(instruction, self.places, self.areas, aliases=self.aliases,
                                       include_relative=not non_takeoff)
        schema = self.schema
        if non_takeoff:
            prompt = ("Takeoff, altitude changes and relative movement are unavailable for this request. "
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
        if allow_unparsed_non_takeoff:
            return self._select_with_fallback(instruction, propose or (self.propose if self.completion is not None else None))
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

    def _select_with_fallback(self, instruction, propose):
        labels = {}
        for group, names, function in (("places", self.places, "goto_place"), ("areas", self.areas, "survey_area")):
            for label, name in (*zip(names, names), *self.aliases.get(group, {}).items()):
                if name in names:
                    labels.setdefault(label.casefold(), set()).add((function, name))

        text = instruction.strip().casefold().replace("’", "'").rstrip(".! ")
        clauses = list(_model_segments(text, labels))
        if not 1 <= len(clauses) <= 8 or not all(clauses):
            raise FlightRejected("Expected one to eight complete flight clauses")
        takeoff = _takeoff_rule(clauses[0])
        prefix = self.validate((takeoff,)) if takeoff else ()
        if takeoff:
            clauses = clauses[1:]
            if not clauses:
                return prefix, "grounded"
        tail = "; then ".join(clauses) if takeoff else instruction
        if takeoff or propose is None:
            grounded = grounded_calls(tail, self.places, self.areas, aliases=self.aliases, paraphrases=propose is None)
            if grounded and all(call.name != "takeoff" for call in grounded):
                return prefix + self.validate(grounded), "grounded"
            if propose is None:
                raise FlightRejected("Some wording is unsupported. Restate the complete request.")

        evidence = []
        for clause in clauses:
            mentions = _label_matches(clause, labels)
            words = self._without_labels(clause, mentions)
            if _TAKEOFF_OR_ALTITUDE.search(_LAUNCH_LOCATION.sub("", words)):
                raise FlightRejected("Takeoff and altitude require an explicit rule-parsed first action")
            if re.search(_RELATIVE + r"\b", words):
                raise FlightRejected("Relative movement requires one explicit direction and a distance with units")
            if _UNSUPPORTED_ACTION.search(words) or re.search(r"\d", words):
                raise FlightRejected("Every part must be supported. An extra action or numeric control is unsupported")
            if len(mentions) > 1 or (mentions and len(labels[mentions[0][0]]) != 1):
                raise FlightRejected("Every named clause needs one unambiguous saved destination")
            if not mentions and not any(pattern.search(words) for name, pattern in _ACTION_SIGNALS.items()
                                        if name != "survey_area"):
                raise FlightRejected("Every part must contain a supported action and saved destinations where required")
            if _LOCAL_LANDING.search(words) and any(_ACTION_SIGNALS[name].search(words) for name in ("land", "hold")):
                raise FlightRejected("Every part must be supported. Landing and hold apply at the current position")
            evidence.append((words, labels[mentions[0][0]] if mentions else ()))

        proposal = self.validate(decode_response(propose(tail, non_takeoff=True)))
        if any(call.name == "takeoff" for call in proposal):
            raise FlightRejected("The model cannot propose an unparsed takeoff")
        if any(call.name == "move_relative" for call in proposal):
            raise FlightRejected("Relative movement only uses the distance and direction parsed from the request")
        if len(proposal) != len(evidence):
            raise FlightRejected("Model proposal does not cover every explicit step")
        for index, (call, (words, destinations)) in enumerate(zip(proposal, evidence)):
            pattern = _ACTION_SIGNALS.get(call.name, _NAVIGATION_SIGNAL)
            competing = any(other.search(words) for name, other in _ACTION_SIGNALS.items() if name != call.name)
            named = call.name in {"goto_place", "survey_area"}
            if (not pattern.search(words) or competing or named != bool(destinations)
                    or (named and (call.name, call.argument) not in destinations)
                    or (call.name == "rtl" and not _HOME_LOCATION.search(words))):
                raise FlightRejected("Model proposal changes a recognized step or saved destination")
            if call.name in {"hold", "rtl", "land"} and index != len(proposal) - 1:
                raise FlightRejected("Hold, return and landing must be the last step")
        return prefix + proposal, "model"

    @staticmethod
    def _without_labels(text, mentions):
        for match in reversed(mentions):
            text = text[:match.start()] + " " + text[match.end():]
        return text

    def __call__(self, instruction):
        calls, _ = self.select(instruction)
        return json.dumps(calls_json(calls))


def route_without_flight(planner, instruction):
    direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
    if direct:
        return (FunctionCall(direct),)
    calls, _ = planner.select(instruction)
    return calls
