"""Extend the V1 synthetic corpus and audit the V2 checkpoint split."""

import argparse
import json
import random
from collections import Counter
from itertools import product
from pathlib import Path

from dronepy.flight.command_handler import RELATIVE_DIRECTIONS, FunctionCall
from dronepy.planner.function_calls import calls_json, relative_move
from training.finetune_lora import sentence_pattern, split_by_pattern
from training.function_call_corpus import AREAS, PLACES, isolated_instructions
from training.function_calls import ROOT, instruction_key
from training.planner_dataset import load_jsonl, validate_example


BASE = ROOT / "examples/function_calls_synthetic_train.jsonl"
HUMAN = ROOT / "examples/function_calls_human.jsonl"
SEED = 4519
FRACTION = 0.12

MOVES = ("Move {d} {n}", "Go {d} by {n}", "Please fly {d} {n}", "Slide {d} by {n}", "Shift {d} {n}")
REFUSALS = (
    "Wait for the crew to wave before you go to {p}",
    "Move {d} by {n} and wait for a cue to touch down",
    "If ground control approves, survey {a}",
    "Head to {p} as soon as the area clears",
    "Fly toward the building somewhere near {p}",
    "Go to that place by {p}",
    "Head to {p}, then attach the delivery box",
    "Survey {a} and stream the camera feed",
    "Move {d} quickly near {p}",
    "Adjust the rotors while approaching {p}",
)


def extension():
    for direction, template, amount, unit in product(RELATIVE_DIRECTIONS, MOVES, (2, 3, 5, 9), ("metres", "feet")):
        text = template.format(d=direction, n=f"{amount} {unit}")
        yield "movement", {"instruction": text, "places": [], "areas": [],
                           "response": calls_json((relative_move(text.casefold()),))}

    for index, (place, area) in enumerate(zip(PLACES[:24], AREAS[:24])):
        direction = RELATIVE_DIRECTIONS[index % len(RELATIVE_DIRECTIONS)]
        distance = f"{3 + index % 8} m"
        for template in REFUSALS:
            text = template.format(p=place, a=area, d=direction, n=distance)
            yield "refusal", {"instruction": text, "places": [place], "areas": [area], "response": {"calls": []}}

        place_alias, area_alias = f"{place.split()[0]} checkpoint", f"{area.split()[0]} grid"
        goto, survey = FunctionCall("goto_place", place), FunctionCall("survey_area", area)
        land, hold = FunctionCall("land"), FunctionCall("hold")
        first = f"move {direction} {distance}"
        ordered = (
            (f"Head to {place_alias}, then survey {area_alias}", (goto, survey)),
            (f"Survey {area_alias}; then visit {place_alias}", (survey, goto)),
            (f"Go to {place_alias} and then land here", (goto, land)),
            (f"Survey {area_alias}; then hold position", (survey, hold)),
            (f"{first.capitalize()}, then land here", (relative_move(first), land)),
        )
        for text, calls in ordered:
            yield "ordered_movement" if calls[0].name == "move_relative" else "aliases_and_order", {
                "instruction": text, "places": [place], "areas": [area],
                "aliases": {"places": {place_alias: place}, "areas": {area_alias: area}},
                "response": calls_json(calls),
            }


def reserved_instructions():
    keys = set().union(*isolated_instructions().values())
    for path in ROOT.glob("function_call_final*_draft.jsonl"):
        keys.update(instruction_key(row["instruction"])
                    for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()))
    return keys


def build(human_path=HUMAN):
    base, human = load_jsonl(BASE), load_jsonl(human_path)
    sources = [*(("v1_synthetic", row) for row in base), *extension(), *(("human", row) for row in human)]
    reserved, seen = reserved_instructions(), set()
    counts, rows = Counter(), []
    for group, row in sources:
        validate_example(row)
        key = instruction_key(row["instruction"])
        if key in reserved or key in seen:
            raise ValueError(f"Duplicate or reserved {group} instruction: {row['instruction']}")
        if any(call["name"] == "takeoff" and call["arguments"] for call in row["response"]["calls"]):
            raise ValueError("Training labels must leave takeoff altitude to the flight rules")
        seen.add(key)
        counts[group] += 1
        rows.append(row)
    random.Random(SEED).shuffle(rows)
    training, validation = split_by_pattern(rows, FRACTION, SEED)
    pattern_sets = [{sentence_pattern(rows[index]) for index in split} for split in (training, validation)]
    assert pattern_sets[0].isdisjoint(pattern_sets[1])
    return rows, {
        "rows": len(rows), "groups": dict(counts), "train_rows": len(training), "validation_rows": len(validation),
        "train_patterns": len(pattern_sets[0]), "validation_patterns": len(pattern_sets[1]),
        "pattern_overlap": 0, "reserved_instruction_overlap": 0, "seed": SEED,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--human", type=Path, default=HUMAN)
    args = parser.parse_args()
    output = args.output.resolve()
    protected = {path.resolve() for path in ROOT.glob("function_call*.jsonl")}
    if output in protected | {args.human.resolve()} or output.is_relative_to(ROOT / "examples"):
        parser.error("Write the combined corpus to a separate generated output path")
    rows, report = build(args.human)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as stream:
        stream.writelines(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
