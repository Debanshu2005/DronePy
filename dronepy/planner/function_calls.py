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


def build_function_prompt(instruction, places, areas, *, aliases=None):
    names = json.dumps({"places": sorted(places), "areas": sorted(areas)}, separators=(",", ":"))
    alias_text = f"Saved aliases (alias to canonical name): {json.dumps(aliases, sort_keys=True)}\n" if aliases else ""
    return (
        alias_text +
        "Translate the pilot request into JSON {\"calls\":[{\"name\":\"...\",\"arguments\":{}}]}.\n"
        "Functions: takeoff (empty arguments), goto_place (place), survey_area (area), move_relative (direction, distance_m), hold, rtl, land.\n"
        "Named destinations must be in the lists below. Survey means a flight pattern. "
        "Never provide takeoff altitude. The application reads it itself. "
        "For relative movement, require an explicit direction and distance unit, then give the distance in metres. "
        "Preserve the order of instructions.\n"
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


_SMALL_NUMBERS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                  "fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBER = (r"[+-]?[0-9]+(?:\.[0-9]+)?|" + "|".join(_SMALL_NUMBERS) + "|(?:"
           + "|".join(_TENS) + r")(?:[ -](?:" + "|".join(_SMALL_NUMBERS[1:10]) + "))?")
_MEASURE = r"(?P<number>" + _NUMBER + r")(?:\s*|-)(?P<unit>meters?|metres?|m|feet|foot|ft)"
_DIRECTION = r"(?P<direction>forward|backwards?|back|left|right|up|down)"
_AIRCRAFT = r"(?:(?:this|the|your) (?:aircraft|drone))"
_DIRECTION_CONTEXT = (r"(?: from (?:here|your (?:present|current) (?:height|position))| along (?:the |your )?current heading"
                      r"| in (?:the direction you're facing|the aircraft's heading frame))?")
_RELATIVE_PATTERNS = (
    rf"(?:move|fly|go|slide|shift|advance|drift|edge|push|come|rise|climb)(?: {_AIRCRAFT})?"
    rf" (?:to (?:the|your) |straight )?{_DIRECTION} (?:by |a distance of |a total of )?{_MEASURE}",
    rf"(?:move|shift|translate|slide) {_MEASURE} (?:to (?:the|your) )?{_DIRECTION}",
    rf"(?:give {_AIRCRAFT} (?:an? )?)(?P<number>{_NUMBER})-(?P<unit>foot|meter|metre) {_DIRECTION} (?:move|shift)",
)
_GOTO = r"(?:go(?: straight| directly| over)? to|fly(?: directly| over)? to|navigate(?: over)? to|head(?: straight)? to|travel(?: directly)? to|move to|visit|proceed to|set course for|make for)"
_SURVEY = r"(?:survey(?: all of| across| the full)?|run (?:a|the) survey (?:at|over|for)|fly (?:the survey pattern|survey passes) (?:over|at))"

_NEGATION = re.compile(r"\b(?:no|not|never|neither|nor|without|avoid|refrain|cancel|skip|stand down|hold off)\b|\b\w+n['\u2019]t\b|\b(?:dont|cant|cannot|wont)\b")
_QUESTION = re.compile(r"(?:^|[.!,:;]\s*)\b(?:can|could|would|should|will|shall|may|is|are|do(?!\s+(?:the|a|an)\b)|does|did|"
                       r"what|why|when|where|who|whom|whose|which|how)\b|\b(?:wonder|tell me whether)\b")
_CONDITION = re.compile(r"\b(?:if|unless|until|whenever|once|when|wherever|provided|assuming|whether|otherwise|"
                        r"before|after|while|tomorrow|every|in case|as long as|as soon as|on condition|only|"
                        r"barring|depending on|subject to|in the event|except)\b")
_SCHEDULE = re.compile(r"^(?:at|on|upon)\b|\b(?:at|on)\s+(?:(?:the|my|your|next|first|second)\s+)+(?:signal|cue|whistle|count|bell)\b")
_SEQUENCE = re.compile(r"\s*[,;]\s*(?:then|next|finally)\s*,?\s+|\s+(?:and then|then)\s+|\s*;\s*")
_WAIT_FOR_CUE = re.compile(
    r"\b(?:wait(?:ing)?|await(?:ing)?|delay(?:ed|ing)?|cues?)\b"
    r"|\b(?:on|at|for|pending)\s+(?:(?:the|my|your|our|a|an|next|first|second)\s+)*"
    r"(?:go[- ]ahead|green light|clearance|signal|command|word|whistle|bell|permission|authorization)\b"
)
_LOW_LEVEL_CONTROL = re.compile(r"\b(?:motors?|rotors?|propellers?|actuators?|throttle|rpm|pwm|escs?|yaw|pitch|roll|"
                                r"airspeed|speed|velocity|thrust|latitude|longitude|coordinates?|acro|geofence)\b")
_TAKEOFF_VERB = r"(?:take[ -]?off|launch|lift[ -]?off)"
_RULE_TAKEOFF = rf"(?:{_TAKEOFF_VERB}|launch {_AIRCRAFT}|get airborne|take flight)"
_TAKEOFF_START = r"(?:(?:begin|start|initiate|execute|perform|commence|carry out) (?:a |the )?|go ahead with (?:a |the )?)?"
_ABOVE_HOME = r"(?: above (?:home|(?:the |your )?(?:launch|take[ -]?off) (?:point|site|position)))?"
_TAKEOFF_SHORTHAND = re.compile(rf"\b{_TAKEOFF_VERB}\s+{_MEASURE}\b")
TAKEOFF_WORDING_HINT = 'Try "take off to 10 m".'
_ACTION_WORDS = {
    "takeoff": re.compile(r"\b(?:take[ -]?off|launch|lift[ -]?off|airborne|take flight)\b"),
    "land": re.compile(r"\b(?:land|landing|touch[ -]?down)\b"),
    "rtl": re.compile(r"\b(?:rtl|return|(?:go|come|fly|head) (?:straight )?(?:back|home))\b"),
    "hold": re.compile(r"\b(?:hold|hover|stay|remain|keep still|keep fixed|maintain)\b"),
}
_LAUNCH_REFERENCE = re.compile(r"\b(?:launch|take[ -]?off) (?:point|site|position|pad|spot|location)\b"
                               r"|\b(?:return|back)[ -]to[ -](?:the )?launch\b")
_DIRECTION_WORDS = {
    "forward": r"forward|forwards|ahead",
    "backward": r"back|backward|backwards|reverse|retreat",
    "left": r"left|leftward",
    "right": r"right|rightward",
    "up": r"up|upward|upwards|ascend|climb|rise|gain",
    "down": r"down|downward|downwards|descend|lower|drop",
}
_MEASUREMENT = re.compile(r"(?<![\w.+-])" + _MEASURE + r"\b(?!\s*/)")
_QUANTITY = re.compile(r"(?<!\w)(?:" + _NUMBER + r"|minus|negative|meters?|metres?|feet|foot|ft)(?!\w)")


def screen_instruction(instruction, *, reject_questions=True):
    text = instruction.strip().casefold().replace("\u2019", "'")
    if not text or len(text) > 1000 or any(ord(char) < 32 for char in text):
        raise FlightRejected("Enter one complete flight instruction")
    # A polite prefix does not turn an indirect question into an instruction.
    query = re.sub(r"^please[ ,]+", "", text)
    if reject_questions and ("?" in text or _QUESTION.search(query)):
        raise FlightRejected("Questions cannot be used as flight instructions")
    if _NEGATION.search(text):
        raise FlightRejected("Negated flight instructions are rejected")
    if _CONDITION.search(text) or _SCHEDULE.search(query):
        raise FlightRejected("Conditional or scheduled flight instructions are rejected")


def mentions_takeoff(instruction):
    return bool(_ACTION_WORDS["takeoff"].search(_LAUNCH_REFERENCE.sub(" ", instruction.casefold())))


def _clause_text(text):
    text = re.sub(r"^(?:(?:please|i (?:want|need) you to)[ ,]+)", "", text.strip())
    return re.sub(r",?\s+please$", "", text)


def _metres(match):
    number, unit = match["number"], match["unit"]
    words = number.replace("-", " ").split()
    if words[0] in _SMALL_NUMBERS:
        value = _SMALL_NUMBERS.index(words[0])
    elif words[0] in _TENS:
        value = 20 + 10 * _TENS.index(words[0]) + (_SMALL_NUMBERS.index(words[1]) if len(words) == 2 else 0)
    else:
        value = float(number)
    return round(value * (0.3048 if unit in {"ft", "feet", "foot"} else 1), 4)


def relative_move(text):
    text = _clause_text(text)
    if text == "go back":
        raise FlightRejected("What do you mean by go back? Give a backward distance with units, or say go back home.")
    directions = (
        (None, _RELATIVE_PATTERNS),
        ("backward", (rf"back up (?:by )?{_MEASURE}",)),
        ("up", (rf"gain {_MEASURE} of height", rf"climb vertically (?:by )?{_MEASURE}")),
        ("down", (rf"lower {_AIRCRAFT} by {_MEASURE}", rf"drop in altitude by {_MEASURE}")),
    )
    for direction, patterns in directions:
        for pattern in patterns:
            if match := re.fullmatch(pattern + _DIRECTION_CONTEXT, text):
                direction = direction or match["direction"]
                distance = _metres(match)
                if not RELATIVE_DISTANCE["minimum"] <= distance <= RELATIVE_DISTANCE["maximum"]:
                    raise FlightRejected("Relative distance must be between 0.5 and 50 metres")
                return FunctionCall("move_relative", RelativeMove("backward" if direction.startswith("back") else direction, distance))


def _label_matches(text, labels):
    names = sorted({label.casefold() for label in labels}, key=lambda label: (-len(label), label))
    if not names:
        return ()
    return tuple(re.finditer(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", text))


def grounded_calls(instruction, places, areas, *, aliases=None, paraphrases=False):
    """Accept the subset that can be independently tied to complete user phrases."""
    source = instruction.strip().casefold().replace("\u2019", "'")
    if not source or len(source) > 1000 or "?" in source:
        return ()
    aliases = aliases or {}
    segments = _SEQUENCE.split(source.rstrip(".!"))
    if not 1 <= len(segments) <= 8:
        return ()
    result = []
    for segment in segments:
        text = _clause_text(segment)
        if move := relative_move(text):
            result.append(move)
        elif takeoff := _takeoff_rule(text):
            result.append(takeoff)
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
    text = _clause_text(clause)
    verb = _TAKEOFF_START + _RULE_TAKEOFF + r"(?: (?:now|immediately))?"
    if (re.fullmatch(verb, text) or
            re.fullmatch(rf"(?:begin|start|initiate|execute|perform|commence|carry out) "
                         rf"(?:(?:the|this) )?(?:(?:aircraft's|drone's) )?"
                         rf"(?:take[ -]?off(?: (?:sequence|procedure))?|launch)(?: now)?|"
                         rf"(?:let's )?(?:get|put) {_AIRCRAFT} (?:in the air|airborne)(?: now)?|"
                         rf"(?:make|time for) {_AIRCRAFT} (?:to )?(?:lift[ -]?off|take flight)|launch {_AIRCRAFT} off the ground", text)):
        return FunctionCall("takeoff")
    patterns = (
        rf"{_TAKEOFF_VERB}\s+{_MEASURE}",
        verb + r"\s*(?:(?:up )?to|at|and (?:climb to|reach)) (?:(?:exactly|an altitude of|a height of) )?" + _MEASURE + _ABOVE_HOME,
        rf"for take[ -]?off,? (?:climb|ascend) to {_MEASURE}{_ABOVE_HOME}",
        rf"with (?:an? )?(?:altitude )?target of {_MEASURE}{_ABOVE_HOME},? {_RULE_TAKEOFF}",
    )
    for pattern in patterns:
        if match := re.fullmatch(pattern, text):
            return FunctionCall("takeoff", _metres(match))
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
        payload = {"prompt": prompt, "n_predict": 160, "temperature": 0, "seed": 1, "cache_prompt": True}
        if schema is not None:
            payload["json_schema"] = schema
        request = Request(self.url, json.dumps(payload).encode(),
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
        prompt = build_function_prompt(instruction, self.places, self.areas, aliases=self.aliases)
        return self.completion(prompt, None if non_takeoff else self.schema)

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
        text = instruction.strip().casefold().replace("\u2019", "'")
        takeoff_mentioned = mentions_takeoff(text)
        try:
            screen_instruction(instruction, reject_questions=not allow_unparsed_non_takeoff or takeoff_mentioned)
        except FlightRejected as exc:
            if takeoff_mentioned:
                raise FlightRejected(f"{exc}. {TAKEOFF_WORDING_HINT}") from exc
            raise
        if allow_unparsed_non_takeoff:
            if _WAIT_FOR_CUE.search(text):
                raise FlightRejected("Waiting and cue-triggered flight instructions are rejected")
            if _LOW_LEVEL_CONTROL.search(text):
                raise FlightRejected("Low-level motor and throttle controls are unsupported")
        calls = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases)
        if calls:
            return self.validate(calls), "grounded"
        if takeoff_mentioned:
            first_clause = _clause_text(_SEQUENCE.split(text.rstrip(".!"), maxsplit=1)[0])
            if ((_TAKEOFF_SHORTHAND.search(text) and not grounded_calls(
                    instruction, self.places, self.areas, aliases=self.aliases, paraphrases=True))
                    or (re.match(rf"{_TAKEOFF_START}{_TAKEOFF_VERB}\b", first_clause)
                        and _takeoff_rule(first_clause) is None)):
                raise FlightRejected(TAKEOFF_WORDING_HINT)
        if allow_unparsed_non_takeoff:
            return self._select_with_fallback(instruction, propose or (self.propose if self.completion is not None else None))
        requested = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases, paraphrases=True)
        if not requested:
            if takeoff_mentioned:
                raise FlightRejected(TAKEOFF_WORDING_HINT)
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
        if propose is None:
            requested = grounded_calls(instruction, self.places, self.areas, aliases=self.aliases, paraphrases=True)
            return self.validate(requested), "grounded"

        proposal = tuple(self._resolve_proposed_name(call)
                         for call in decode_response(propose(instruction, non_takeoff=True)))
        self.validate(proposal)
        labels = {}
        for group, names, function in (("places", self.places, "goto_place"), ("areas", self.areas, "survey_area")):
            for label, name in (*zip(names, names), *self.aliases.get(group, {}).items()):
                if name in names:
                    labels.setdefault(label.casefold(), set()).add((function, name))

        text = instruction.casefold().replace("\u2019", "'")
        mentions = _label_matches(text, labels)
        destinations = iter(mentions)
        for call in proposal:
            if call.name in {"goto_place", "survey_area"} and not any(
                    labels[match[0]] == {(call.name, call.argument)} for match in destinations):
                raise FlightRejected("Every proposed saved destination must appear in text order")

        # Words inside saved names cannot authorize separate flight actions or measurements.
        for match in reversed(mentions):
            text = text[:match.start()] + " " + text[match.end():]
        action_counts = {name: len(pattern.findall(_LAUNCH_REFERENCE.sub(" ", text) if name == "takeoff" else text))
                         for name, pattern in _ACTION_WORDS.items()}
        for call in proposal:
            if call.name in action_counts:
                if action_counts[call.name] == 0:
                    raise FlightRejected(f"No matching {call.name} word in the request")
                action_counts[call.name] -= 1
        if any(call.name == "takeoff" for call in proposal):
            first_clause = _SEQUENCE.split(text.strip().rstrip(".!"), maxsplit=1)[0]
            if _takeoff_rule(first_clause) is None:
                raise FlightRejected(TAKEOFF_WORDING_HINT)
        return self.validate(self._extract_quantities(proposal, text)), "model"

    @staticmethod
    def _extract_quantities(calls, text):
        measured = [call for call in calls if call.name in {"takeoff", "move_relative"}]
        matches = tuple(_MEASUREMENT.finditer(text))
        remaining = _MEASUREMENT.sub(" ", text)
        if _QUANTITY.search(remaining) or re.search(r"\b(?:minus|negative)\b|(?<!\w)-\s+\d", text):
            raise FlightRejected("A flight quantity needs one unambiguous number and unit")
        if len(matches) > 1 or (matches and len(measured) != 1):
            raise FlightRejected("A flight quantity must identify one takeoff or relative move")
        if not measured:
            return calls
        if len(measured) > 1:
            raise FlightRejected("Preview takeoff and relative movement separately")
        target = measured[0]
        if target.name == "takeoff":
            if target.argument is not None:
                raise FlightRejected("The model cannot supply altitude")
            if not matches and re.search(r"\b(?:altitude|height|climb|ascend|reach)\b", remaining):
                raise FlightRejected("The requested takeoff altitude needs a number and unit")
            computed = FunctionCall("takeoff", _metres(matches[0]) if matches else None)
        else:
            directions = {name for name, words in _DIRECTION_WORDS.items()
                          if re.search(rf"\b(?:{words})\b", remaining)}
            if not matches or directions != {target.argument.direction}:
                raise FlightRejected("Relative movement requires one matching direction and a distance with units")
            distance = _metres(matches[0])
            if not RELATIVE_DISTANCE["minimum"] <= distance <= RELATIVE_DISTANCE["maximum"]:
                raise FlightRejected("Relative distance must be between 0.5 and 50 metres")
            computed = FunctionCall("move_relative", RelativeMove(target.argument.direction, distance))
        return tuple(computed if call is target else call for call in calls)

    def _resolve_proposed_name(self, call):
        if call.name == "goto_place":
            names, aliases = self.places, self.aliases.get("places", {})
        elif call.name == "survey_area":
            names, aliases = self.areas, self.aliases.get("areas", {})
        else:
            return call
        name = _saved_name(call.argument.casefold(), names, aliases)
        return FunctionCall(call.name, name) if name is not None else call

    def __call__(self, instruction):
        calls, _ = self.select(instruction)
        return json.dumps(calls_json(calls))


def route_without_flight(planner, instruction):
    direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
    if direct:
        return (FunctionCall(direct),)
    calls, _ = planner.select(instruction)
    return calls
