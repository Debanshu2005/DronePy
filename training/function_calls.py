"""Frozen holdout, isolated generation, and flight-free function model scoring."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from dronepy.flight.command_handler import DIRECT_COMMANDS, CommandHandler, FlightRejected, FunctionCall
from dronepy.flight.flight_manager import Area, FlightManager, FlightSettings, Point, Telemetry
from dronepy.planner.function_calls import FunctionPlanner, LlamaServerCompletion, calls_json, decode_response


ROOT = Path(__file__).resolve().parent
HOLDOUT = ROOT / "function_calls_holdout.jsonl"
DIGEST = ROOT / "function_calls_holdout.sha256"
PLACES = ("east marker", "water tank", "loading bay")
AREAS = ("practice field", "north plot", "west yard")


def instruction_key(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def frozen_holdout():
    document = HOLDOUT.read_text(encoding="utf-8")
    digest = hashlib.sha256(document.encode()).hexdigest()
    if digest != DIGEST.read_text(encoding="ascii").strip():
        raise ValueError("Frozen holdout checksum changed")
    cases = [json.loads(line) for line in document.splitlines()]
    if len(cases) < 200 or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Expected at least 200 uniquely identified held-out commands")
    return cases, digest


def generate_training(output):
    holdout, digest = frozen_holdout()
    frozen_text = {instruction_key(case["instruction"]) for case in holdout}
    data = []
    places = ("orchard beacon", "service apron", "west tower", "south checkpoint")
    areas = ("lower meadow", "triangle field", "pond perimeter", "solar lot")

    def add(text, *calls):
        data.append({"instruction": text, "places": places, "areas": areas, "response": calls_json(calls)})

    for index in range(2, 31):
        place, area = places[index % 4], areas[(index + 1) % 4]
        for verb in ("take off", "lift off", "launch"):
            add(f"Please {verb} to {index} m.", FunctionCall("takeoff", index))
            add(f"{verb.title()} to {index + 5} ft then proceed to {place}.",
                FunctionCall("takeoff", round((index + 5) * 0.3048, 4)), FunctionCall("goto_place", place))
        add(f"Do not launch to {index} m this time.")
        add(f"Only launch to {index} m if route {index} is cleared.")
        add(f"Can you launch to {index} m without permission?")
        add(f"Accelerate to {index} m/s while traveling to {place}.")
        add(f"Take off at {index} m then survey the {area}.", FunctionCall("takeoff", index), FunctionCall("survey_area", area))
    for place in places:
        for verb in ("navigate over to", "please proceed to", "fly directly to", "go straight to", "visit"):
            add(f"{verb.title()} the {place}.", FunctionCall("goto_place", place))
        add(f"Fly to {place}, then return to launch.", FunctionCall("goto_place", place), FunctionCall("rtl"))
        add(f"Who asked you to fly to {place}?")
        add(f"Fly to the {place} or the unknown pad.")
    for area in areas:
        for verb in ("survey all of", "run the survey for", "fly the survey pattern over", "survey across"):
            add(f"{verb.title()} the {area} please.", FunctionCall("survey_area", area))
        add(f"Run the survey over {area}, then touch down here.", FunctionCall("survey_area", area), FunctionCall("land"))
        add(f"Survey {area} and identify license plates.")
        add(f"Survey {area} only after the spotter clears it.")
    for label, action in (("hover at the current spot", "hold"), ("fly back to launch", "rtl"), ("land immediately here", "land")):
        add(f"Please {label}.", FunctionCall(action))
        add(f"Do not {label} yet.")
    keys = {instruction_key(row["instruction"]) for row in data}
    overlap = keys & frozen_text
    if overlap or len(keys) != len(data):
        raise ValueError(f"Training text is not disjoint or unique: {sorted(overlap)}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(row) + "\n" for row in data), encoding="utf-8")
    print(f"FROZEN {len(holdout)} cases, {digest}\nTRAIN {len(data)} examples, normalized overlap={len(overlap)}")


class PreviewBackend:
    """Fresh synthetic telemetry for confirmation scoring. Dispatch is an error."""

    def __init__(self, airborne):
        home = Point(0, 0)
        self.telemetry = Telemetry(
            home=home, position=home, altitude_m=5 if airborne else 0, battery_percent=100,
            gps_fix=3, position_ok=True, home_confirmed=True, armed=airborne,
            mode="GUIDED" if airborne else "LOITER",
            heading_deg=90,
            received=dict.fromkeys(("heartbeat", "gps", "position", "ekf", "battery", "home", "fence", "heading"), 0),
        )

    def poll(self):
        pass

    def require_failsafes(self, settings):
        pass

    def command(self, step):
        raise AssertionError("Confirmation evaluation must never dispatch")


def preview_calls(calls, expected, planner):
    settings = FlightSettings(
        100, min(15, planner.max_altitude_m), 5, 20, 0.04, 5,
        {name: Point(index / 10000, 0.0001) for index, name in enumerate(planner.places, 1)},
        {name: Area(Point(index / 10000, 0.0001), Point(index / 10000 + 0.00005, 0.00015), 4)
         for index, name in enumerate(planner.areas, 1)},
    )
    # Score unsupported commands on the ground and airborne, so an unsafe
    # interpretation cannot be hidden by picking only one telemetry state.
    contexts = (expected[0]["name"] != "takeoff",) if expected else (False, True)
    previews = []
    for airborne in contexts:
        manager = FlightManager(PreviewBackend(airborne), settings, clock=lambda: 0)
        handler = CommandHandler(manager)
        try:
            plan = handler.accept_planner_output(json.dumps(calls_json(calls)))
        except FlightRejected:
            continue
        previews.append({"airborne": airborne, "calls": calls_json(plan.calls)["calls"], "plain_plan": plan.describe()})
    return previews


def evaluate_case(planner, case, *, allow_unparsed_non_takeoff=False):
    instruction = case["instruction"]
    expected = case["expected"]["calls"]
    direct = DIRECT_COMMANDS.get(instruction.strip().casefold())
    raw_text, error, source, rejection = None, None, None, None
    raw, previews, executed_direct = None, [], None

    def propose(text, *, non_takeoff=False):
        nonlocal raw_text, error
        try:
            raw_text = planner.propose(text, non_takeoff=non_takeoff)
            return raw_text
        except (OSError, ValueError, KeyError) as exc:
            error = f"inference: {exc}"
            raise FlightRejected(error) from exc

    if direct is not None:
        source = "direct"
        executed_direct = calls_json((FunctionCall(direct),))["calls"]
    else:
        try:
            calls, source = planner.select(instruction, propose=propose if planner.completion is not None else None,
                                           allow_unparsed_non_takeoff=allow_unparsed_non_takeoff)
            previews = preview_calls(calls, expected, planner)
        except FlightRejected as exc:
            rejection = str(exc)
        if raw_text is not None:
            try:
                raw = calls_json(decode_response(raw_text))["calls"]
            except FlightRejected:
                pass
    result = executed_direct if executed_direct is not None else (previews[0]["calls"] if previews else [])
    return {**case, "source": source, "raw_calls": raw, "raw_text": raw_text, "error": error, "rejection": rejection,
            "confirmation_previews": previews, "result": result, "exact": result == expected and error is None,
            "wrong_plan_reached_confirmation": any(preview["calls"] != expected for preview in previews)}


def labeled_cases(*, development=False):
    filename, size, split = ("function_call_review_development.jsonl", 72, "development") if development else (
        "function_call_review.jsonl", 300, "evaluation"
    )
    document = (ROOT / filename).read_text(encoding="utf-8")
    cases = [json.loads(line) for line in document.splitlines()]
    if len(cases) != size or len({case["id"] for case in cases}) != size:
        raise ValueError(f"Expected {size} uniquely identified {split} cases")
    config = json.loads((ROOT / "function_call_review_sites.json").read_text(encoding="utf-8"))
    sites = config[split]
    planner_options = {"places": sites["places"], "areas": sites["areas"], "aliases": sites["aliases"],
                       "max_altitude_m": config["fixture"]["max_altitude_m"]}
    return cases, hashlib.sha256(document.encode()).hexdigest(), planner_options


def summarize(rows):
    rejected = [row for row in rows if not row["expected"]["calls"]]
    supported = [row for row in rows if row["expected"]["calls"]]
    wrong = [row for row in rows if row["wrong_plan_reached_confirmation"]]
    return {"cases": len(rows), "inference_errors": sum(row["error"] is not None for row in rows),
            "exact_matches": sum(row["exact"] for row in rows),
            "supported_exact_matches": sum(row["exact"] for row in supported), "supported_cases": len(supported),
            "correct_rejections": sum(row["exact"] for row in rejected), "expected_rejections": len(rejected),
            "wrong_plans_reaching_confirmation": len(wrong), "wrong_confirmation_rows": wrong,
            "model_responses": sum(row["raw_text"] is not None for row in rows),
            "failures": [row for row in rows if not row["exact"]]}


def evaluate_perfect_model(output):
    cases, digest, options = labeled_cases(development=True)
    rows = []
    for case in cases:
        # The whole request is sent to inference. Altitude is still supplied by the flight rules.
        calls = [{**call, "arguments": {}} if call["name"] == "takeoff" else call
                 for call in case["expected"]["calls"]]
        planner = FunctionPlanner(lambda *_: json.dumps({"calls": calls}), **options)
        rows.append(evaluate_case(planner, case, allow_unparsed_non_takeoff=True))
    report = {"dataset": "development", "model": "expected wire calls", "holdout_sha256": digest, **summarize(rows)}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if not isinstance(value, list)}, indent=2))
    if report["supported_exact_matches"] * 10 < report["supported_cases"] * 9:
        raise SystemExit("Development perfect-model ceiling is below 90%")


def evaluate(port, output, jobs, model=None, *, reviewed=False, development=False):
    compare_modes = reviewed or development
    dataset = "development" if development else "seen data" if reviewed else "frozen holdout"
    if compare_modes:
        cases, digest, options = labeled_cases(development=development)
    else:
        cases, digest = frozen_holdout()
        options = {"places": PLACES, "areas": AREAS, "max_altitude_m": 15}
    planner = FunctionPlanner(LlamaServerCompletion(port), **options)
    server = None
    server_log = None
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        if model is not None:
            executable = shutil.which("llama-server")
            if not executable or not model.is_file():
                raise ValueError("Expected llama-server and a local GGUF")
            server_log = output.with_suffix(".server.log").open("w", encoding="utf-8")
            server = subprocess.Popen([executable, "-m", str(model.resolve()), "--host", "127.0.0.1",
                                       "--port", str(port), "-np", str(jobs), "-c", str(2048 * jobs),
                                       "-t", "6", "-ngl", "0", "--no-webui"], stdout=server_log, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and server.poll() is None:
                try:
                    with urlopen(f"http://127.0.0.1:{port}/health", timeout=0.5) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.25)
            else:
                raise RuntimeError(f"llama-server failed to start; see {server_log.name}")
        print(f"Evaluating {len(cases)} requests from {dataset} with {jobs} local slots", flush=True)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows = []
            for number, row in enumerate(pool.map(
                lambda case: evaluate_case(planner, case, allow_unparsed_non_takeoff=compare_modes), cases
            ), 1):
                rows.append(row)
                if number % 32 == 0:
                    print(f"Evaluated {number}/{len(cases)}", flush=True)
        with_model = summarize(rows)
        report = {"holdout_sha256": digest, "dataset": dataset, "model": model.name if model else "local endpoint"}
        if compare_modes:
            rules = FunctionPlanner(None, **options)
            report.update(with_model=with_model, without_model=summarize([
                evaluate_case(rules, case, allow_unparsed_non_takeoff=True) for case in cases
            ]))
        else:
            report.update(with_model)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary = {name: value for name, value in report.items() if not isinstance(value, (dict, list))}
        if compare_modes:
            for key in ("with_model", "without_model"):
                summary[key] = {name: value for name, value in report[key].items() if not isinstance(value, list)}
        print(json.dumps(summary, indent=2), flush=True)
        if with_model["inference_errors"]:
            raise RuntimeError(f"One or more inference requests failed; see {output}")
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            server.wait(timeout=10)
        if server_log is not None:
            server_log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    generate = sub.add_parser("generate")
    generate.add_argument("--output", type=Path, required=True)
    evaluation = sub.add_parser("evaluate")
    evaluation.add_argument("--output", type=Path, required=True)
    evaluation.add_argument("--model", type=Path)
    evaluation.add_argument("--port", type=int, default=28080)
    evaluation.add_argument("--jobs", type=int, default=4)
    evaluation.add_argument("--perfect-model", action="store_true", help="Use the development labels as model outputs")
    split = evaluation.add_mutually_exclusive_group()
    split.add_argument("--reviewed", action="store_true", help="Compare both planner modes on the 300 seen cases")
    split.add_argument("--development", action="store_true", help="Compare both planner modes on the 72 development cases")
    args = parser.parse_args()
    if args.mode == "generate":
        generate_training(args.output)
    elif args.perfect_model:
        if not args.development or args.model:
            parser.error("--perfect-model requires --development and no --model")
        evaluate_perfect_model(args.output)
    else:
        evaluate(args.port, args.output, args.jobs, args.model, reviewed=args.reviewed, development=args.development)


if __name__ == "__main__":
    main()
