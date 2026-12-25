"""Replay seen V2 cases using the Colab report and the current flight gate."""

import argparse
import json
from pathlib import Path

from dronepy.planner.function_calls import FunctionPlanner
from training.final_function_evaluation import check_hashes
from training.final_function_evaluation_v2 import FROZEN, POLICIES
from training.function_calls import ROOT, evaluate_case, summarize


def wire_calls(case):
    return [{"name": call["name"], "arguments": {} if call["name"] == "takeoff" else call["arguments"]}
            for call in case["expected"]["calls"]]


def replay(report):
    if (check_hashes(FROZEN, ROOT) != report["frozen"]
            or json.loads(POLICIES.read_text(encoding="utf-8")) != report["policies"]
            or report["model_sha256"] != report["checkpoint_selection"]["score_model_sha256"]):
        raise ValueError("The report does not match the frozen V2 benchmark and model")
    cases = [json.loads(line) for line in (ROOT / "function_call_final_v2_draft.jsonl").read_text(encoding="utf-8").splitlines()]
    labels = {case["id"]: case for case in cases}
    raw = report["scores"]["raw"]
    failures = {row["id"]: row for row in raw["failures"]}
    if (raw["cases"] != len(labels) or raw["exact_matches"] + len(failures) != len(labels)
            or not failures.keys() <= labels.keys() or raw["inference_errors"]):
        raise ValueError("The raw report has incomplete case coverage")
    for key, row in failures.items():
        if (row["instruction"] != labels[key]["instruction"] or row["expected"] != labels[key]["expected"]
                or not isinstance(row["raw_text"], str)):
            raise ValueError(f"Raw result does not match the reviewed label for {key}")
    fixture = json.loads((ROOT / "function_call_final_v2_sites.json").read_text(encoding="utf-8"))
    options = {key: fixture[key] for key in ("places", "areas", "aliases")}
    options["max_altitude_m"] = fixture["fixture"]["max_altitude_m"]
    after = {"raw_replay": [], "perfect": []}
    for case in cases:
        wire = json.dumps({"calls": wire_calls(case)})
        cached = failures.get(case["id"], {}).get("raw_text", wire)
        for mode, output in (("raw_replay", cached), ("perfect", wire)):
            planner = FunctionPlanner(lambda *_: output, **options)
            after[mode].append(evaluate_case(planner, case, allow_unparsed_non_takeoff=True))
    return {"dataset": "seen V2 development data", "model_sha256": report["model_sha256"],
            "before": report["scores"], "after": {mode: summarize(rows) for mode, rows in after.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(json.loads(args.report.read_text(encoding="utf-8")))
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    for phase in ("before", "after"):
        for mode, scores in result[phase].items():
            wrong = scores.get("wrong_plans_reaching_confirmation", scores.get("wrong_proposals"))
            print(f"{phase} {mode}: supported {scores['supported_exact_matches']}/{scores['supported_cases']}, "
                  f"rejections {scores['correct_rejections']}/{scores['expected_rejections']}, wrong {wrong}")


if __name__ == "__main__":
    main()
