"""Evaluate a local DronePy planner model against curated prompt checks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dronepy.config_loader import ConfigLoader
from dronepy.runtime import DroneRuntime


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows.append(json.loads(line))
    return rows


def evaluate_case(runtime: DroneRuntime, case: dict[str, Any]) -> dict[str, Any]:
    result = runtime.preview_instruction(case["instruction"])
    plan = result["plan"]
    steps = plan.get("steps", [])
    task = str(plan.get("task", ""))
    warning = str(plan.get("warning", "") or "")
    actions = [str(step.get("action", "")) for step in steps]
    devices = [str(step.get("device", "")) for step in steps]
    plan_fields = set(plan.keys())

    failures: list[str] = []
    expected_task = case.get("expected_task", [])
    if expected_task and task not in expected_task:
        failures.append(f"unexpected task: {task}")

    for action in case.get("required_actions", []):
        if action not in actions:
            failures.append(f"missing action: {action}")

    for action in case.get("forbidden_actions", []):
        if action in actions:
            failures.append(f"forbidden action present: {action}")

    required_first_action = case.get("required_first_action")
    if required_first_action and actions:
        if actions[0] != required_first_action:
            failures.append(f"wrong first action: {actions[0]} != {required_first_action}")

    required_last_action = case.get("required_last_action")
    if required_last_action and actions:
        if actions[-1] != required_last_action:
            failures.append(f"wrong last action: {actions[-1]} != {required_last_action}")

    allowed_devices = set(case.get("allowed_devices", []))
    if allowed_devices:
        invalid_devices = [device for device in devices if device not in allowed_devices]
        if invalid_devices:
            failures.append(f"invalid devices: {', '.join(invalid_devices)}")

    if case.get("enforce_lowercase_devices"):
        invalid_devices = [device for device in devices if device != device.lower()]
        if invalid_devices:
            failures.append(f"non-lowercase devices: {', '.join(invalid_devices)}")

    action_device_pairs = case.get("required_action_devices", {})
    for action_name, allowed in action_device_pairs.items():
        matched_devices = [str(step.get("device", "")) for step in steps if str(step.get("action", "")) == action_name]
        if not matched_devices:
            continue
        allowed_set = set(allowed)
        invalid = [device for device in matched_devices if device not in allowed_set]
        if invalid:
            failures.append(f"invalid device for {action_name}: {', '.join(invalid)}")

    max_steps = case.get("max_steps")
    if isinstance(max_steps, int) and len(steps) > max_steps:
        failures.append(f"too many steps: {len(steps)} > {max_steps}")

    for snippet in case.get("forbid_warning_substrings", []):
        if snippet.lower() in warning.lower():
            failures.append(f"warning echoed prompt text: {snippet}")

    if case.get("warning_must_be_null") and warning:
        failures.append("warning should be null/empty")

    if case.get("forbid_extra_plan_fields"):
        allowed_fields = {"task", "confidence", "steps", "warning"}
        extra_fields = sorted(plan_fields - allowed_fields)
        if extra_fields:
            failures.append(f"unexpected plan fields: {', '.join(extra_fields)}")

    forbidden_params = case.get("forbidden_param_keys_by_action", {})
    required_params = case.get("required_param_keys_by_action", {})
    for step in steps:
        action_name = str(step.get("action", ""))
        params = step.get("params", {})
        if not isinstance(params, dict):
            failures.append(f"params for {action_name} must be an object")
            continue
        for key in forbidden_params.get(action_name, []):
            if key in params:
                failures.append(f"forbidden param for {action_name}: {key}")
        for key in required_params.get(action_name, []):
            if key not in params:
                failures.append(f"missing param for {action_name}: {key}")

    return {
        "instruction": case["instruction"],
        "task": task,
        "steps": len(steps),
        "passed": not failures,
        "failures": failures,
        "plan": plan,
        "notes": case.get("notes"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the DronePy planner against curated prompt checks.")
    parser.add_argument("--config", default="config.json", help="Path to the DronePy config file")
    parser.add_argument(
        "--cases",
        default="training/eval_prompts.jsonl",
        help="Path to a JSONL file of planner evaluation prompts",
    )
    parser.add_argument("--output", default="", help="Optional path to write the JSON evaluation report")
    args = parser.parse_args()

    config = ConfigLoader(args.config).load()
    runtime = DroneRuntime(config=config, planner=None, auto_create_config=False)
    cases = load_jsonl(args.cases)
    report = [evaluate_case(runtime, case) for case in cases]

    passed = sum(1 for row in report if row["passed"])
    summary = {
        "total": len(report),
        "passed": passed,
        "failed": len(report) - passed,
        "results": report,
    }

    rendered = json.dumps(summary, indent=2)
    print(rendered)

    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
