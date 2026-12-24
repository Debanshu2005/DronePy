"""Light comparison policy for the single-drone final evaluation."""

from dronepy.flight.command_handler import FlightRejected
from dronepy.planner.function_calls import (
    FunctionPlanner, _LAUNCH_LOCATION, _MODEL_SEPARATOR, _TAKEOFF_OR_ALTITUDE,
    _label_matches, _takeoff_rule, decode_response, grounded_calls,
)


class LightFlightValidator(FunctionPlanner):
    """Keep schema, text grounding, shared screening, and rule-only altitude."""

    def _select_with_fallback(self, instruction, propose):
        text = instruction.strip().casefold().replace("’", "'").rstrip(".! ")
        prefix = ()
        whole_takeoff = _takeoff_rule(text)
        if whole_takeoff:
            return self.validate((whole_takeoff,)), "grounded"
        separator = _MODEL_SEPARATOR.search(text)
        tail = instruction
        if separator and separator[0].strip() not in {"or", "as you"}:
            takeoff = _takeoff_rule(text[:separator.start()].strip())
            if takeoff:
                prefix = self.validate((takeoff,))
                tail = text[separator.end():].strip()
                calls = grounded_calls(tail, self.places, self.areas, aliases=self.aliases)
                if calls and all(call.name != "takeoff" for call in calls):
                    return prefix + self.validate(calls), "grounded"

        if _TAKEOFF_OR_ALTITUDE.search(_LAUNCH_LOCATION.sub("", tail.casefold())):
            raise FlightRejected("Takeoff and altitude require an explicit rule-parsed first action")
        if propose is None:
            raise FlightRejected("The model fallback is unavailable")
        proposal = self.validate(decode_response(propose(tail, non_takeoff=True)))
        if any(call.name == "takeoff" for call in proposal):
            raise FlightRejected("The model cannot propose takeoff")
        if any(call.name == "move_relative" for call in proposal):
            raise FlightRejected("Relative movement only uses the distance and direction parsed from the request")

        labels = {}
        for function, group, names in (("goto_place", "places", self.places), ("survey_area", "areas", self.areas)):
            for label, name in (*zip(names, names), *self.aliases.get(group, {}).items()):
                if name in names:
                    labels.setdefault(label.casefold(), set()).add((function, name))
        mentions = iter(_label_matches(tail.casefold(), labels))
        for call in proposal:
            if call.name in {"goto_place", "survey_area"} and not any(
                labels[match[0]] == {(call.name, call.argument)} for match in mentions
            ):
                raise FlightRejected("Every proposed destination must appear by saved name or alias in text order")
        if len(prefix) + len(proposal) > 8:
            raise FlightRejected("Expected at most eight calls")
        return prefix + proposal, "model"
