"""Helpers for validating and formatting DronePy planner training examples."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dronepy.planner.prompt_builder import build_planner_prompt
from dronepy.planner.function_calls import build_function_prompt, decode_response

REQUIRED_TOP_LEVEL = {
    "instruction",
    "hardware",
    "behavior",
    "recent_missions",
    "response",
}

REQUIRED_RESPONSE_FIELDS = {"task", "confidence", "steps", "warning"}
REQUIRED_STEP_FIELDS = {"action", "device", "params"}


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    """Load a JSONL dataset file into memory."""
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {line_number}: {exc}") from exc
        validate_example(record)
        records.append(record)
    return records


def validate_example(example: dict[str, Any]) -> None:
    """Raise ValueError if a training example does not match the required shape."""
    if "places" in example or "areas" in example:
        required = {"instruction", "places", "areas", "response"}
        if (not required <= set(example) <= required | {"aliases"} or not isinstance(example["instruction"], str)
                or not example["instruction"].strip()):
            raise ValueError("Invalid function-call training example")
        for key in ("places", "areas"):
            if not isinstance(example[key], list) or any(not isinstance(name, str) or not name.strip() for name in example[key]):
                raise ValueError(f"Expected named destinations in {key}")
        aliases = example.get("aliases", {})
        if not isinstance(aliases, dict) or aliases.keys() - {"places", "areas"}:
            raise ValueError("Invalid saved aliases")
        for kind, names in aliases.items():
            if not isinstance(names, dict) or any(not isinstance(alias, str) or not alias.strip()
                                                  or name not in example[kind] for alias, name in names.items()):
                raise ValueError(f"Each alias must point to a saved name in {kind}")
        calls = decode_response(json.dumps(example["response"]))
        for call in calls:
            if call.name == "goto_place" and call.argument not in example["places"]:
                raise ValueError("Unknown place in function-call training example")
            if call.name == "survey_area" and call.argument not in example["areas"]:
                raise ValueError("Unknown area in function-call training example")
        return
    missing = REQUIRED_TOP_LEVEL - set(example)
    if missing:
        raise ValueError(f"Example missing required fields: {', '.join(sorted(missing))}")

    if not isinstance(example["instruction"], str) or not example["instruction"].strip():
        raise ValueError("Example instruction must be a non-empty string.")

    hardware = example["hardware"]
    if not isinstance(hardware, dict):
        raise ValueError("Example hardware must be an object.")
    if "fc" not in hardware or "sensors" not in hardware:
        raise ValueError("Example hardware must include 'fc' and 'sensors'.")
    if not isinstance(hardware["fc"], dict):
        raise ValueError("Example hardware.fc must be an object.")
    if "controller_family" not in hardware["fc"] and "family" not in hardware["fc"]:
        raise ValueError("Example hardware.fc must include 'controller_family' or 'family'.")
    if not isinstance(hardware["sensors"], list):
        raise ValueError("Example hardware.sensors must be a list.")

    response = example["response"]
    if not isinstance(response, dict):
        raise ValueError("Example response must be an object.")
    missing_response = REQUIRED_RESPONSE_FIELDS - set(response)
    if missing_response:
        raise ValueError(f"Example response missing fields: {', '.join(sorted(missing_response))}")
    if not isinstance(response["steps"], list):
        raise ValueError("Example response.steps must be a list.")
    for index, step in enumerate(response["steps"]):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index} must be an object.")
        missing_step = REQUIRED_STEP_FIELDS - set(step)
        if missing_step:
            raise ValueError(f"Step {index} missing fields: {', '.join(sorted(missing_step))}")


def build_prompt(example: dict[str, Any]) -> str:
    """Build the exact planner prompt format used by DronePy."""
    validate_example(example)
    if "places" in example:
        return build_function_prompt(example["instruction"], example["places"], example["areas"],
                                     aliases=example.get("aliases"))

    fc = example["hardware"]["fc"]
    controller_family = fc["controller_family"] if "controller_family" in fc else fc["family"]
    return build_planner_prompt(
        instruction=example["instruction"],
        controller_family=controller_family,
        armed=fc["armed"],
        battery_voltage=fc["battery_voltage"],
        sensors=example["hardware"]["sensors"],
        behavior=example["behavior"],
        recent_missions=example["recent_missions"],
    )


def format_supervised_text(example: dict[str, Any]) -> str:
    """Return a single text sample ready for instruction fine-tuning."""
    prompt = build_prompt(example)
    response = json.dumps(example["response"], indent=2, sort_keys=True)
    return f"{prompt}\n{response}"
