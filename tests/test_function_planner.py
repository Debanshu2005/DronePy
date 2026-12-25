import json
import hashlib
import unittest
from pathlib import Path
from unittest.mock import Mock

from dronepy.flight.command_handler import FlightRejected, FunctionCall
from dronepy.planner.function_calls import FunctionPlanner, calls_json, route_without_flight
from training.function_calls import AREAS, PLACES, evaluate_case, frozen_holdout, instruction_key
from training.planner_dataset import build_prompt, format_supervised_text, load_jsonl


PINNED_V2_PROMPT_HASH = "e84d06cea9becdff092bc1d6b961374744bce0d7585ae93ab506dc93786143ae"


class FunctionPlannerTests(unittest.TestCase):
    def test_selects_registered_calls_and_converts_feet(self):
        expected = (FunctionCall("takeoff", 6.096), FunctionCall("goto_place", "east marker"))
        model = Mock(return_value=json.dumps(calls_json(expected)))
        planner = FunctionPlanner(model, PLACES, AREAS)
        self.assertEqual(route_without_flight(planner, "Take off to 20 feet, then fly to east marker"), expected)
        model.assert_not_called()

    def test_takeoff_shorthand_requires_a_unit_and_bypasses_model(self):
        model = Mock()
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        for instruction, altitude in (
                ("take off 10m", 10), ("TAKEOFF 10 m", 10), ("take-off 10 metres", 10),
                ("launch 20ft", 6.096), ("lift off 10.5m", 10.5),
                ("take off to 10 m", 10), ("takeoff at 10m", 10)):
            with self.subTest(instruction=instruction):
                self.assertEqual(planner.select(instruction, allow_unparsed_non_takeoff=True),
                                 ((FunctionCall("takeoff", altitude),), "grounded"))
        for instruction in ("take off 1 m", "takeoff 16m"):
            with self.subTest(instruction=instruction), self.assertRaisesRegex(FlightRejected, "configured limits"):
                planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.assert_not_called()

    def test_takeoff_wording_rejections_show_example(self):
        model = Mock(return_value='{"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        for instruction in ("take off 10", "launch ten", "lift off 10 mph", "take off 10m or 12m",
                            "take off 10m then take a photo", "takeoff to 10m and deliver a package",
                            "Do not take-off 10 m", "takeoff 10m if it is safe", "Could you launch 10m?",
                            "lift off 10m?", "quickly take off 10m"):
            with self.subTest(instruction=instruction), self.assertRaisesRegex(FlightRejected, r'Try "take off to 10 m"\.'):
                planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.assert_not_called()

    def test_guards_against_wrong_and_unsupported_motion(self):
        model = Mock(return_value='{"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        for command in ("Do not take off", "Don’t launch", "Take off if the wind drops", "Could you take off",
                        "Launch once GPS locks", "Would you launch?", "Never go to the east marker",
                        "At the second whistle go to loading bay", "Take off on my signal"):
            with self.subTest(command=command), self.assertRaises(FlightRejected):
                route_without_flight(planner, command)
        self.assertEqual(route_without_flight(planner, "Take off to 4 m"), (FunctionCall("takeoff", 4),))
        for command in ("Take off to -2 m", "Take off to 500 m"):
            with self.assertRaisesRegex(FlightRejected, "altitude"):
                planner.select(command)
        model.assert_not_called()

    def test_fallback_checks_saved_names_and_configured_limits(self):
        model = Mock(return_value='{"calls":[{"name":"goto_place","arguments":{"place":"east marker"}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        calls, source = planner.select("Please make east marker your next destination")
        self.assertEqual((calls, source), ((FunctionCall("goto_place", "east marker"),), "model"))
        self.assertIn("east marker", model.call_args.args[0])
        self.assertEqual(model.call_args.args[1]["properties"]["calls"]["maxItems"], 8)
        for result in (calls_json((FunctionCall("goto_place", "invented"),)),
                       calls_json((FunctionCall("survey_area", "invented"),)),
                       calls_json((FunctionCall("takeoff", 16),)),
                       calls_json((FunctionCall("takeoff", 1),))):
            model.return_value = json.dumps(result)
            with self.subTest(result=result), self.assertRaises(FlightRejected):
                planner.select("Please make east marker your next destination")

    def test_wrong_names_and_uncovered_request_never_reach_confirmation(self):
        model = Mock(return_value='{"calls":[{"name":"goto_place","arguments":{"place":"east marker"}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        case = {"instruction": "Reposition by the water tank", "expected": calls_json((FunctionCall("goto_place", "water tank"),))}
        result = evaluate_case(planner, case)
        self.assertFalse(result["wrong_plan_reached_confirmation"])
        self.assertEqual(result["confirmation_previews"], [])
        for command in ("go to east marker and take a photo", "survey practice field then collect a sample",
                        "take off to 5", "take off to 5 or 6 metres", "go to east marker then go to the tower",
                        "tell me about takeoff", "rise to 5 metres"):
            with self.subTest(command=command), self.assertRaises(FlightRejected):
                planner.select(command)

    def test_alias_requires_same_canonical_name_and_model_schema_has_no_altitude(self):
        model = Mock(return_value='{"calls":[{"name":"goto_place","arguments":{"place":"east marker"}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS, aliases={"places": {"beacon": "east marker"}})
        self.assertEqual(planner.select("Make the beacon your next destination"),
                         ((FunctionCall("goto_place", "east marker"),), "model"))
        self.assertEqual(planner.select("Fly to the beacon"), ((FunctionCall("goto_place", "east marker"),), "grounded"))
        self.assertNotIn("altitude_m", json.dumps(planner.schema))

    def test_a_fallback_cannot_supply_altitude_even_when_it_matches(self):
        instruction = "Take off to 20 feet, then make east marker your next destination"
        picked = (FunctionCall("takeoff"), FunctionCall("goto_place", "east marker"))
        model = Mock(return_value=json.dumps(calls_json(picked)))
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        self.assertEqual(planner.select(instruction), ((FunctionCall("takeoff", 6.096), picked[1]), "model"))
        model.return_value = json.dumps(calls_json((FunctionCall("takeoff", 6.096), picked[1])))
        with self.assertRaisesRegex(FlightRejected, "model cannot supply altitude"):
            planner.select(instruction)

    def test_unparsed_fallback_is_opt_in_and_checks_destination_mentions(self):
        picked = (FunctionCall("goto_place", "east marker"),)
        model = Mock(return_value=json.dumps(calls_json(picked)))
        planner = FunctionPlanner(model, PLACES, AREAS, aliases={"places": {"beacon": "east marker"}})
        instruction = "Bring the drone to the beacon"
        with self.assertRaises(FlightRejected):
            planner.select(instruction)
        model.assert_not_called()
        self.assertEqual(planner.select(instruction, allow_unparsed_non_takeoff=True), (picked, "model"))
        schema = model.call_args.args[1]
        self.assertIsNone(schema)
        for instruction in ("Bring the drone to the water tank", "Bring the drone to beaconless"):
            with self.subTest(instruction=instruction), self.assertRaisesRegex(FlightRejected, "destination"):
                planner.select(instruction, allow_unparsed_non_takeoff=True)

    def test_unparsed_fallback_preserves_screening_and_never_creates_takeoff(self):
        model = Mock(return_value='{"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        for instruction in ("Don't bring the drone to east marker", "Don\u2019t bring the drone to east marker",
                            "Bring the drone to east marker if clear"):
            with self.subTest(instruction=instruction), self.assertRaises(FlightRejected):
                planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.assert_not_called()
        with self.assertRaisesRegex(FlightRejected, "No matching takeoff word"):
            planner.select("Bring the drone to east marker", allow_unparsed_non_takeoff=True)
        for instruction in ("Launch to 5 then bring it to east marker", "Climb to 7 metres over east marker"):
            with self.subTest(instruction=instruction), self.assertRaises(FlightRejected):
                planner.select(instruction, allow_unparsed_non_takeoff=True)

    def test_unparsed_fallback_grounds_return_word_and_requires_preview(self):
        survey = FunctionCall("survey_area", "practice field")
        home = FunctionCall("rtl")
        model = Mock(return_value=json.dumps(calls_json((survey, home))))
        planner = FunctionPlanner(model, PLACES, AREAS)
        instruction = "Run the stored survey for practice field, then return to launch"
        case = {"instruction": instruction, "expected": calls_json((survey, home))}
        row = evaluate_case(planner, case, allow_unparsed_non_takeoff=True)
        self.assertTrue(row["exact"])
        self.assertIn("Return to the launch point", row["confirmation_previews"][0]["plain_plan"])
        model.return_value = json.dumps(calls_json((survey,)))
        self.assertEqual(planner.select(instruction, allow_unparsed_non_takeoff=True), ((survey,), "model"))
        model.return_value = json.dumps(calls_json((survey, FunctionCall("land"))))
        with self.assertRaisesRegex(FlightRejected, "No matching land word"):
            planner.select(instruction, allow_unparsed_non_takeoff=True)

    def test_confirmed_planner_screens_waiting_and_low_level_control_before_inference(self):
        model = Mock()
        planner = FunctionPlanner(model, PLACES, AREAS)
        cases = {
            "Wait for my nod and go to east marker": "Waiting",
            "Survey practice field on the operator's cue": "Waiting",
            "Fly to east marker on our go-ahead": "Waiting",
            "Reduce propeller speed": "Low-level",
            "Go to east marker and set the throttle to half": "Low-level",
            "Set PWM duty cycle": "Low-level",
        }
        for instruction, error in cases.items():
            with self.subTest(instruction=instruction), self.assertRaisesRegex(FlightRejected, error):
                planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.assert_not_called()

    def test_keyword_gate_can_miss_unsupported_actions_and_questions(self):
        survey = FunctionCall("survey_area", "practice field")
        model = Mock(return_value=json.dumps(calls_json((survey,))))
        planner = FunctionPlanner(model, PLACES, AREAS)
        for instruction in ("Conduct a survey over practice field and read the sign",
                            "Record audio as you survey practice field",
                            "Conduct a survey over practice field. Open the hatch",
                            "Could you tell me how long a survey of practice field takes?"):
            with self.subTest(instruction=instruction):
                row = evaluate_case(planner, {"instruction": instruction, "expected": {"calls": []}},
                                    allow_unparsed_non_takeoff=True)
                self.assertTrue(row["wrong_plan_reached_confirmation"])
        with self.assertRaisesRegex(FlightRejected, "saved destination"):
            planner.select("Land at the unlisted dock", allow_unparsed_non_takeoff=True)

    def test_connector_in_a_saved_name_stays_part_of_its_clause(self):
        calls = (FunctionCall("goto_place", "pines and oaks"), FunctionCall("land"))
        model = Mock(return_value=json.dumps(calls_json(calls)))
        planner = FunctionPlanner(model, ("pines and oaks",), ())
        self.assertEqual(planner.select("Make a flight to pines and oaks and land now",
                                        allow_unparsed_non_takeoff=True), (calls, "model"))

    def test_model_can_handle_unparsed_word_order_and_must_keep_destination_order(self):
        forward = (FunctionCall("goto_place", "east marker"), FunctionCall("goto_place", "loading bay"))
        model = Mock(return_value=json.dumps(calls_json(forward)))
        planner = FunctionPlanner(model, PLACES, AREAS, aliases={"places": {"beacon": "east marker"}})
        instruction = "The beacon is where I want the aircraft to fly, then loading bay is the next destination"
        self.assertEqual(planner.select(instruction, allow_unparsed_non_takeoff=True), (forward, "model"))
        model.return_value = json.dumps(calls_json(forward[::-1]))
        with self.assertRaisesRegex(FlightRejected, "saved destination"):
            planner.select(instruction, allow_unparsed_non_takeoff=True)

    def test_fallback_uses_the_full_v2_training_prompt_and_verifies_rule_only_takeoff(self):
        destination = FunctionCall("goto_place", "east marker")
        model = Mock(return_value=json.dumps(calls_json((FunctionCall("takeoff"), destination))))
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        tail = "east marker is where I need the drone to fly"
        instruction = "Initiate takeoff to 20 ft, then " + tail
        calls, source = planner.select(instruction, allow_unparsed_non_takeoff=True)
        self.assertEqual((calls, source), ((FunctionCall("takeoff", 6.096), destination), "model"))
        training = {"instruction": instruction, "places": list(PLACES), "areas": list(AREAS),
                    "response": calls_json((FunctionCall("takeoff"), destination))}
        self.assertEqual(model.call_args.args, (build_prompt(training), None))
        model.reset_mock()
        with self.assertRaisesRegex(FlightRejected, "configured limits"):
            planner.select("Initiate takeoff to 80 ft, then " + tail, allow_unparsed_non_takeoff=True)

    def test_inference_prompt_matches_pinned_v2_training_bytes(self):
        model = Mock()
        aliases = {"places": {"l'été": "east marker"}}
        planner = FunctionPlanner(model, ("east marker",), ("practice field",), aliases=aliases)
        instruction = "Fly to l'été, then land."
        example = {"instruction": instruction, "places": ["east marker"], "areas": ["practice field"],
                   "aliases": aliases, "response": {"calls": []}}
        for fallback in (False, True):
            planner.propose(instruction, non_takeoff=fallback)
            prompt = model.call_args.args[0]
            self.assertEqual(prompt, build_prompt(example))
            self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(), PINNED_V2_PROMPT_HASH)

    def test_unrequested_terminal_and_other_extra_steps_are_blocked(self):
        from training.light_flight_validator import LightFlightValidator

        goto = FunctionCall("goto_place", "east marker")
        for policy in (FunctionPlanner, LightFlightValidator):
            for extra in ("land", "rtl", "hold", "goto_place"):
                extra_call = FunctionCall(extra, "loading bay" if extra == "goto_place" else None)
                for proposal in ((goto, extra_call), (extra_call,)):
                    model = Mock(return_value=json.dumps(calls_json(proposal)))
                    planner = policy(model, PLACES, AREAS)
                    with self.subTest(policy=policy, proposal=proposal), self.assertRaises(FlightRejected):
                        planner.select("Bring the drone to east marker", allow_unparsed_non_takeoff=True)
        model = Mock(return_value=json.dumps(calls_json((goto, FunctionCall("land")))))
        planner = FunctionPlanner(model, ("landing pad", "east marker"), AREAS)
        model.return_value = json.dumps(calls_json((FunctionCall("goto_place", "landing pad"), FunctionCall("land"))))
        with self.assertRaisesRegex(FlightRejected, "No matching land word"):
            planner.select("Bring the drone to landing pad", allow_unparsed_non_takeoff=True)

    def test_fallback_resolves_declared_aliases_without_accepting_another_destination(self):
        model = Mock(return_value=json.dumps(calls_json((FunctionCall("goto_place", "beacon"),))))
        aliases = {"places": {"beacon": "east marker", "shed": "loading bay"}}
        planner = FunctionPlanner(model, PLACES, AREAS, aliases=aliases)
        expected = (FunctionCall("goto_place", "east marker"),)
        self.assertEqual(planner.select("Bring the drone to the beacon", allow_unparsed_non_takeoff=True), (expected, "model"))
        with self.assertRaisesRegex(FlightRejected, "saved destination"):
            planner.select("Bring the drone to the shed", allow_unparsed_non_takeoff=True)

    def test_emergencies_do_not_invoke_model_and_malformed_payload_rejects(self):
        model = Mock(return_value='here is JSON: {"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        self.assertEqual(route_without_flight(planner, " STOP "), (FunctionCall("hold"),))
        self.assertEqual(route_without_flight(planner, "land"), (FunctionCall("land"),))
        self.assertEqual(route_without_flight(planner, "rtl"), (FunctionCall("rtl"),))
        model.assert_not_called()
        with self.assertRaises(FlightRejected):
            route_without_flight(planner, "Send the aircraft skyward")

    def test_holdout_is_frozen_and_train_data_does_not_overlap(self):
        held, _ = frozen_holdout()
        path = Path(__file__).resolve().parents[1] / "training/examples/function_calls_train.jsonl"
        records = load_jsonl(path)
        self.assertFalse({instruction_key(row["instruction"]) for row in held} &
                         {instruction_key(row["instruction"]) for row in records})
        self.assertIn("Pilot request:", format_supervised_text(records[0]))

    def test_review_draft_labels_and_split_are_structurally_separate(self):
        folder = Path(__file__).resolve().parents[1] / "training"
        keys = {instruction_key(row["instruction"]) for row in frozen_holdout()[0]}
        for filename, total in (("function_call_review.jsonl", 300), ("function_call_review_development.jsonl", 72)):
            rows = [json.loads(line) for line in (folder / filename).read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), total)
            for row in rows:
                key = instruction_key(row["instruction"])
                self.assertNotIn(key, keys)
                keys.add(key)
                for call in row["model_expected"]["calls"]:
                    if call["name"] == "takeoff":
                        self.assertEqual(call["arguments"], {})
