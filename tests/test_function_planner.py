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
        self.assertIn("east marker", model.call_args.args[0])
        self.assertEqual(model.call_args.args[1]["properties"]["calls"]["maxItems"], 8)

    def test_guards_against_wrong_and_unsupported_motion(self):
        model = Mock(return_value='{"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        for command in ("Do not take off", "Take off if the wind drops", "Take off then take a photo", "Take off to 4 m", "Go to the other marker"):
            with self.subTest(command=command), self.assertRaises(FlightRejected):
                route_without_flight(planner, command)
        case = {"instruction": "Do not take off", "expected": {"calls": []}}
        result = evaluate_case(planner, case)
        self.assertTrue(result["raw_wrong_motion"])
        self.assertFalse(result["guarded_wrong_motion"])

    def test_emergencies_do_not_invoke_model_and_malformed_payload_rejects(self):
        model = Mock(return_value='here is JSON: {"calls":[{"name":"takeoff","arguments":{}}]}')
        planner = FunctionPlanner(model, PLACES, AREAS)
        self.assertEqual(route_without_flight(planner, " STOP "), (FunctionCall("hold"),))
        self.assertEqual(route_without_flight(planner, "land"), (FunctionCall("land"),))
        self.assertEqual(route_without_flight(planner, "rtl"), (FunctionCall("rtl"),))
        model.assert_not_called()
        with self.assertRaises(FlightRejected):
            route_without_flight(planner, "takeoff")

    def test_holdout_is_frozen_and_train_data_does_not_overlap(self):
        held, _ = frozen_holdout()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "train.jsonl"
            generate_training(path)
            records = load_jsonl(path)
            self.assertFalse({instruction_key(row["instruction"]) for row in held} &
                             {instruction_key(row["instruction"]) for row in records})
            self.assertIn("Pilot request:", format_supervised_text(records[0]))
