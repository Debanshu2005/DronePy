import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from dronepy.flight.command_handler import FlightRejected, FunctionCall
from dronepy.planner.function_calls import FunctionPlanner, calls_json, route_without_flight
from training.function_calls import AREAS, PLACES, evaluate_case, frozen_holdout, generate_training, instruction_key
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

    def test_wrong_fallback_is_recorded_only_after_real_flight_preview_checks(self):
        model = Mock(return_value='{"calls":[{"name":"goto_place","arguments":{"place":"east marker"}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS, max_altitude_m=15)
        case = {"instruction": "Reposition by the water tank", "expected": calls_json((FunctionCall("goto_place", "water tank"),))}
        result = evaluate_case(planner, case)
        self.assertTrue(result["wrong_plan_reached_confirmation"])
        preview, = result["confirmation_previews"]
        self.assertIn("Fly to 'east marker'", preview["plain_plan"])
        self.assertFalse(evaluate_case(planner, {**case, "expected": calls_json((FunctionCall("takeoff"),))})
                         ["wrong_plan_reached_confirmation"])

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
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "train.jsonl"
            generate_training(path)
            records = load_jsonl(path)
            self.assertFalse({instruction_key(row["instruction"]) for row in held} &
                             {instruction_key(row["instruction"]) for row in records})
            self.assertIn("Pilot request:", format_supervised_text(records[0]))
