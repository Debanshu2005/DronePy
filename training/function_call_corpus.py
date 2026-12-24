"""Build an isolated synthetic corpus for the six registered flight functions."""

import argparse
import json
import random
from collections import Counter
from itertools import product
from pathlib import Path

from dronepy.flight.command_handler import FunctionCall
from dronepy.planner.function_calls import calls_json
from training.function_calls import ROOT, frozen_holdout, instruction_key
from training.planner_dataset import validate_example


PLACES = (
    "jasper landing", "copper intake", "raven kiosk", "linen gate", "coral depot", "iron dais",
    "osprey post", "amber awning", "birch platform", "granite shed", "violet pier", "hazel turnout",
    "maple cabin", "flint tower", "elm shelter", "pearl rack", "ribbon pavilion", "heather culvert",
    "willow bridge", "cedar bench", "cobalt relay", "sable crossing", "stonecrop stop", "dune marker",
    "poppy pump", "ochre lookout", "chalk stair", "saffron wagon", "weaver dock", "cairn ramp",
    "redwood stand", "chalkstone terrace", "reed station", "linen canopy", "yarrow door", "plum turntable",
    "silver tank", "mica yard", "minnow jetty", "daisy sign", "crane shed", "juniper alcove",
    "beech silo", "salt depot", "topaz booth", "lichen pad", "bramble crane", "indigo crossing",
    "rustic waterwheel", "sparrow fence", "glass gantry", "alder station",
)
AREAS = (
    "silt garden", "ravine beds", "switchgrass patch", "foxglove strip", "quartz run", "fern clearing",
    "pepper terraces", "moss hollow", "marsh rectangle", "berry allotment", "wren enclosure", "gorse strip",
    "sunflower block", "shale field", "fallow pasture", "spruce glade", "thistle grid", "heath lot",
    "kestrel paddock", "sage basin", "clover bank", "cedar common", "rye section", "sorrel lawn",
    "tamarisk flats", "currant rows", "cattail court", "balsam spread", "alder fan", "hillside verge",
    "maize rectangle", "pumice beds", "gentian tract", "basalt square", "hemlock parcel", "mint terraces",
    "starwort panel", "mallow sweep", "acorn benchland", "pinyon hollow", "violet grove", "paver rectangle",
    "meadowlark strip", "fir plain", "fescue block", "lupin lot", "iris meadow", "rush enclosure",
    "cypress perimeter", "marram banks", "cranberry bog", "rowan field",
)

GOTO = (
    "Make {p} your destination", "Head straight to the {p}", "Navigate over to {p}",
    "End this leg at {p}", "Bring the aircraft to {p}", "Fly over to the {p}",
    "Proceed to the {p}", "Have the aircraft fly to {p}", "Travel directly to {p}",
    "Move to the {p}", "Set course for {p}", "Go over to {p}", "Visit the {p}",
    "Make for {p}", "I need the aircraft to end up at {p}", "Send the aircraft to {p}",
)
SURVEY = (
    "Conduct a survey over {a}", "Survey across the {a}", "Run the stored survey of {a}",
    "Fly the survey pattern at {a}", "Sweep the {a} with the survey pattern",
    "Perform an aerial survey of {a}", "Survey all of {a}", "Begin the survey at {a}",
    "Fly survey passes over {a}", "Run a survey for the {a}", "Use the survey pattern over {a}",
    "Survey the full {a}", "Start the {a} survey", "Fly a survey over the {a}",
    "Cover {a} using the saved survey pattern", "Complete the survey grid over {a}",
)
BARE_TAKEOFF = (
    "Take off", "Begin a takeoff", "Launch the aircraft", "Lift off", "Get airborne", "Take flight",
    "Start the takeoff procedure", "Initiate liftoff", "Launch immediately", "Perform a takeoff",
)
MEASURED_TAKEOFF = (
    "Take off and climb to {h}", "Launch to {h}", "Lift off at {h}", "Take off to exactly {h}",
    "Begin a takeoff to {h}", "Take off and reach {h} above home", "Set a takeoff target of {h} and launch",
    "Launch now to {h}", "Take off to {h} above the launch point", "Bring the drone airborne to {h}",
)
TERMINALS = {
    "hold": ("Hold position", "Hover in place", "Stay right here", "Keep this position", "Maintain your current position",
             "Hold the aircraft here", "Stay at your current coordinates", "Remain stationary in the air"),
    "rtl": ("Return home", "Return to launch", "Head back to the launch point", "Go back to where you started",
            "Fly back to the takeoff position", "Initiate return to launch", "Come back to the launch site", "Go back to launch"),
    "land": ("Land here", "Touch down here", "Begin the landing", "Land at your current position", "Bring the drone down here",
             "Land directly below your current position", "Land the aircraft now", "Set the aircraft down here"),
}
PREFIXES = ("{}", "Please {}", "I need you to {}", "I want you to {}", "Go ahead and {}")
NEGATIVE = {
    "negation": ("Do not navigate to {p}", "Never survey {a}", "Skip the survey for {a}", "Avoid flying to {p}",
                 "Do not lift off toward {p}"),
    "question": ("Could you fly to {p}?", "What would a survey of {a} involve?", "Is it safe to head to {p}?",
                 "May the drone survey {a}?", "How far is the {p}?"),
    "timing": ("Wait for my cue before heading to {p}", "Survey {a} on my go-ahead", "Fly to {p} once I confirm",
               "Survey {a} tomorrow morning", "Proceed to {p} after the ground crew signals"),
    "ambiguity": ("Fly to {p} or {other}", "Survey either {a} or the closest area", "Go to the unnamed tower near {p}",
                  "Choose a location around {p} on your own", "Survey an unspecified part of {a}"),
    "unavailable_action": ("Photograph the exterior of {p}", "Measure the wind over {a}", "Identify all the objects at {p}",
                           "Run thermal imaging over {a}", "Circle the {p} several times"),
    "partial_plan": ("Fly to {p} and count the doors", "Survey {a}, then record a voice memo", "Open the hatch at {p} then land",
                     "Make a video while you fly to {p}", "Survey {a} and send the report by email"),
    "low_level": ("Fly to {p} at {n} percent throttle", "Increase motor power then head to {p}",
                  "Adjust the propeller RPM over {p}", "Set PWM duty to {n} percent near {p}",
                  "Change yaw directly over {a}"),
    "invalid_altitude": ("Launch with the number {n} and then fly to {p}", "Take off to {n} mph toward {p}",
                         "Launch to {n} metres or {above} feet then visit {p}", "Take off to {above} m then head to {p}",
                         "Take off to {n} knots then survey {a}"),
}


def styled(phrases):
    for phrase, wrapper in product(phrases, PREFIXES):
        yield wrapper.format(phrase if wrapper == "{}" else phrase[0].lower() + phrase[1:])


def isolated_instructions():
    sources = {"legacy_holdout": frozen_holdout()[0]}
    for split, suffix in (("reviewed", ""), ("development", "_development")):
        document = (ROOT / f"function_call_review{suffix}.jsonl").read_text(encoding="utf-8")
        sources[split] = [json.loads(line) for line in document.splitlines()]
    return {name: {instruction_key(row["instruction"]) for row in rows} for name, rows in sources.items()}


def build_corpus():
    randomizer = random.Random(4519)
    seen = set().union(*isolated_instructions().values())
    records, counts = [], Counter()

    def add_group(group, size, candidates):
        pool = list(candidates)
        randomizer.shuffle(pool)
        for text, calls in pool:
            key = instruction_key(text)
            if key in seen:
                continue
            seen.add(key)
            places = {call.argument for call in calls if call.name == "goto_place"}
            areas = {call.argument for call in calls if call.name == "survey_area"}
            # Mentioned training sites are available even in rejected and distractor requests.
            places.update(name for name in PLACES if name in text.casefold())
            areas.update(name for name in AREAS if name in text.casefold())
            saved = []
            for required, names in ((places, PLACES), (areas, AREAS)):
                options = sorted(required) + randomizer.sample([name for name in names if name not in required], 5 - len(required))
                randomizer.shuffle(options)
                saved.append(options)
            row = {"instruction": text, "places": saved[0], "areas": saved[1], "response": calls_json(calls)}
            validate_example(row)
            records.append(row)
            counts[group] += 1
            if counts[group] == size:
                return
        raise ValueError(f"Insufficient distinct {group} examples after excluding evaluation commands")

    takeoff = FunctionCall("takeoff")
    heights = [f"{value} {unit}" for value, unit in (*product(range(2, 16), ("m", "metres")),
                                                      *product(range(7, 49, 2), ("ft", "feet")))]
    add_group("bare_takeoff", 40, ((text, (takeoff,)) for text in styled(BARE_TAKEOFF)))
    add_group("measured_takeoff", 260, ((template.format(h=height), (takeoff,))
                                        for template, height in product(MEASURED_TAKEOFF, heights)))
    add_group("goto_place", 540, ((phrase.format(p=place), (FunctionCall("goto_place", place),))
                                  for phrase, place in product(GOTO, PLACES)))
    add_group("survey_area", 500, ((phrase.format(a=area), (FunctionCall("survey_area", area),))
                                   for phrase, area in product(SURVEY, AREAS)))
    for name, phrases in TERMINALS.items():
        add_group(name, 30, ((text, (FunctionCall(name),)) for text in styled(phrases)))

    sequences = []
    for index, (place, area) in enumerate(zip(PLACES, AREAS)):
        goto, survey = FunctionCall("goto_place", place), FunctionCall("survey_area", area)
        for variant in range(12):
            go = GOTO[variant].format(p=place)
            scan = SURVEY[(variant + index) % len(SURVEY)].format(a=area).lower()
            finish_name = tuple(TERMINALS)[variant % 3]
            finish = TERMINALS[finish_name][(index + variant) % 8].lower()
            connector = (", then ", " and then ", "; then ")[variant % 3]
            if variant % 2:
                launch = BARE_TAKEOFF[variant % len(BARE_TAKEOFF)]
            else:
                height = heights[(index + variant) % len(heights)]
                launch = MEASURED_TAKEOFF[variant % len(MEASURED_TAKEOFF)].format(h=height)
            sequences.extend(((go + connector + scan + connector + finish, (goto, survey, FunctionCall(finish_name))),
                              (launch + connector + go[0].lower() + go[1:], (takeoff, goto)),
                              (scan.capitalize() + connector + finish, (survey, FunctionCall(finish_name)))))
    add_group("sequence", 1050, sequences)

    for group, templates in NEGATIVE.items():
        candidates = ((template.format(p=place, a=area, other=PLACES[(i + 13) % len(PLACES)], n=i + 4, above=i + 20), ())
                      for i, (place, area) in enumerate(zip(PLACES, AREAS)) for template in templates)
        add_group(group, 190, candidates)

    randomizer.shuffle(records)
    return records, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() in {path.resolve() for path in ROOT.glob("function_call*.jsonl")}:
        raise ValueError("Choose a separate path for the synthetic corpus")
    records, counts = build_corpus()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
    print(json.dumps({"rows": len(records), "external_rows": 0, "groups": counts}, indent=2))


if __name__ == "__main__":
    main()
