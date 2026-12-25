"""Replay seen V2 cases using the Colab report and the current flight gate."""

import argparse
import json
from pathlib import Path

from dronepy.planner.function_calls import FunctionPlanner
from training.final_function_evaluation import FROZEN as V1_FROZEN, check_hashes
from training.final_function_evaluation_v2 import FROZEN, POLICIES
from training.function_calls import AREAS, PLACES, ROOT, evaluate_case, frozen_holdout, labeled_cases, summarize


def wire_calls(case):
    return [{"name": call["name"], "arguments": {} if call["name"] == "takeoff" else call["arguments"]}
            for call in case["expected"]["calls"]]


def _site_cases(manifest, case_name, site_name):
    check_hashes(manifest, ROOT)
    cases = [json.loads(line) for line in (ROOT / case_name).read_text(encoding="utf-8").splitlines()]
    fixture = json.loads((ROOT / site_name).read_text(encoding="utf-8"))
    options = {key: fixture[key] for key in ("places", "areas", "aliases")}
    options["max_altitude_m"] = fixture["fixture"]["max_altitude_m"]
    return cases, options


def _score(cases, options, saved=None):
    rows = []
    for case in cases:
        wire = json.dumps({"calls": wire_calls(case)})
        output = wire if saved is None else saved.get(case["id"], wire)
        planner = FunctionPlanner(lambda *_: output, **options)
        rows.append(evaluate_case(planner, case, allow_unparsed_non_takeoff=True))
    return summarize(rows)


def replay(report):
    if (check_hashes(FROZEN, ROOT) != report["frozen"]
            or json.loads(POLICIES.read_text(encoding="utf-8")) != report["policies"]
            or report["model_sha256"] != report["checkpoint_selection"]["score_model_sha256"]):
        raise ValueError("The report does not match the frozen V2 benchmark and model")
    cases, options = _site_cases(FROZEN, "function_call_final_v2_draft.jsonl", "function_call_final_v2_sites.json")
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
    after = {"raw_replay": _score(cases, options, {key: row["raw_text"] for key, row in failures.items()}),
             "perfect": _score(cases, options)}
    return {"dataset": "seen V2 development data", "model_sha256": report["model_sha256"],
            "before": report["scores"], "after": after}


def all_seen(report):
    v2 = replay(report)
    development, _, dev_options = labeled_cases(development=True)
    reviewed, _, reviewed_options = labeled_cases()
    legacy, _ = frozen_holdout()
    v1, v1_options = _site_cases(V1_FROZEN, "function_call_final_draft.jsonl", "function_call_final_sites.json")
    datasets = {
        "legacy_holdout": (legacy, {"places": PLACES, "areas": AREAS, "max_altitude_m": 15}),
        "development": (development, dev_options),
        "reviewed": (reviewed, reviewed_options),
        "V1_final": (v1, v1_options),
    }
    return {"model_sha256": v2["model_sha256"], "seen_sets": {
        **{name: {"perfect": _score(cases, opts), "raw_replay": None} for name, (cases, opts) in datasets.items()},
        "V2_final": v2["after"],
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--all-seen", action="store_true", help="Include perfect proposals on the other seen sets")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    result = all_seen(report) if args.all_seen else replay(report)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    phases = result["seen_sets"] if args.all_seen else {phase: result[phase] for phase in ("before", "after")}
    for phase, modes in phases.items():
        for mode, scores in modes.items():
            if scores is None:
                print(f"{phase} {mode}: unavailable (no saved Qwen V2 outputs)")
                continue
            wrong = scores.get("wrong_plans_reaching_confirmation", scores.get("wrong_proposals"))
            print(f"{phase} {mode}: supported {scores['supported_exact_matches']}/{scores['supported_cases']}, "
                  f"rejections {scores['correct_rejections']}/{scores['expected_rejections']}, wrong {wrong}")


if __name__ == "__main__":
    main()
