import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from dronepy.flight.command_handler import FlightRejected, FunctionCall
from dronepy.planner.function_calls import FunctionPlanner, calls_json, route_without_flight
from training.function_calls import AREAS, PLACES, evaluate_case, frozen_holdout, instruction_key
from training.planner_dataset import format_supervised_text, load_jsonl


class FunctionPlannerTests(unittest.TestCase):
    def test_selects_registered_calls_and_converts_feet(self):
        expected = (FunctionCall("takeoff", 6.096), FunctionCall("goto_place", "east marker"))
        model = Mock(return_value=json.dumps(calls_json(expected)))
        planner = FunctionPlanner(model, PLACES, AREAS)
        self.assertEqual(route_without_flight(planner, "Take off to 20 feet, then fly to east marker"), expected)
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
        self.assertNotIn('"takeoff"', json.dumps(schema))
        for instruction in ("Bring the drone to the water tank", "Bring the drone to beaconless"):
            with self.subTest(instruction=instruction), self.assertRaisesRegex(FlightRejected, "destination"):
                planner.select(instruction, allow_unparsed_non_takeoff=True)

    def test_unparsed_fallback_preserves_screening_and_never_creates_takeoff(self):
        model = Mock(return_value='{"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        for instruction in ("Don't bring the drone to east marker", "Could you bring it to east marker",
                            "Bring the drone to east marker if clear", "Launch to 5 then bring it to east marker",
                            "Begin with liftoff and fly to east marker", "Climb to 7 metres over east marker"):
            with self.subTest(instruction=instruction), self.assertRaises(FlightRejected):
                planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.assert_not_called()
        with self.assertRaisesRegex(FlightRejected, "cannot propose an unparsed takeoff"):
            planner.select("Bring the drone to east marker", allow_unparsed_non_takeoff=True)

    def test_unparsed_fallback_preserves_explicit_steps_and_requires_preview(self):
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
        with self.assertRaisesRegex(FlightRejected, "every explicit step"):
            planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.return_value = json.dumps(calls_json((survey, FunctionCall("land"))))
        with self.assertRaisesRegex(FlightRejected, "changes a recognized step"):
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

    def test_unknown_or_extra_clauses_block_the_whole_model_request(self):
        survey = FunctionCall("survey_area", "practice field")
        model = Mock(return_value=json.dumps(calls_json((survey,))))
        planner = FunctionPlanner(model, PLACES, AREAS)
        for instruction in ("Conduct a survey over practice field and read the sign",
                            "Record audio as you survey practice field",
                            "Conduct a survey over practice field. Open the hatch",
                            "Land at the unlisted dock"):
            with self.subTest(instruction=instruction), self.assertRaisesRegex(FlightRejected, "Every part|simultaneous"):
                planner.select(instruction, allow_unparsed_non_takeoff=True)
        model.assert_not_called()

        instruction = "Conduct a survey over practice field and land now"
        with self.assertRaisesRegex(FlightRejected, "every explicit step"):
            planner.select(instruction, allow_unparsed_non_takeoff=True)
        complete = (survey, FunctionCall("land"))
        model.return_value = json.dumps(calls_json(complete))
        self.assertEqual(planner.select(instruction, allow_unparsed_non_takeoff=True), (complete, "model"))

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

    def test_fallback_only_sends_the_non_takeoff_remainder_to_the_model(self):
        destination = FunctionCall("goto_place", "east marker")
        model = Mock(return_value=json.dumps(calls_json((destination,))))
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        tail = "east marker is where I need the drone to fly"
        calls, source = planner.select("Initiate takeoff to 20 ft, then " + tail, allow_unparsed_non_takeoff=True)
        self.assertEqual((calls, source), ((FunctionCall("takeoff", 6.096), destination), "model"))
        self.assertIn(tail.casefold(), model.call_args.args[0])
        self.assertNotIn("20 ft", model.call_args.args[0])
        model.reset_mock()
        with self.assertRaisesRegex(FlightRejected, "configured limits"):
            planner.select("Initiate takeoff to 80 ft, then " + tail, allow_unparsed_non_takeoff=True)
        model.assert_not_called()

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
