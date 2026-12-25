"""Run the approved final evaluation once with the sealed comparison policies."""

import argparse
import hashlib
import json
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from dronepy.flight.command_handler import FlightRejected
from dronepy.planner.function_calls import FunctionPlanner, LlamaServerCompletion, calls_json, decode_response
from training.function_calls import ROOT, evaluate_case, summarize
from training.light_flight_validator import LightFlightValidator


FROZEN = ROOT / "function_call_final.sha256.json"
POLICIES = ROOT / "function_call_final_policies.sha256.json"
POLICY_FILES = (
    "dronepy/planner/function_calls.py", "dronepy/flight/command_handler.py", "dronepy/flight/flight_manager.py",
    "training/light_flight_validator.py", "training/function_calls.py", "training/final_function_evaluation.py",
)


def text_hash(path):
    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def check_hashes(manifest, directory):
    hashes = json.loads(manifest.read_text(encoding="utf-8"))
    for name, expected in hashes.items():
        if text_hash(directory / name) != expected:
            raise ValueError(f"Frozen file changed: {name}")
    return hashes


def freeze_policies():
    check_hashes(FROZEN, ROOT)
    hashes = {name: text_hash(ROOT.parent / name) for name in POLICY_FILES}
    with POLICIES.open("x", encoding="utf-8") as handle:
        json.dump(hashes, handle, indent=2)
        handle.write("\n")
    print(f"Sealed {len(hashes)} source files covering both policies and the scorer")


def score_raw(case, model):
    expected = case["expected"]["calls"]
    wire = [{**call, "arguments": {}} if call["name"] == "takeoff" else call for call in expected]
    raw_text, result, error, malformed = None, None, None, None
    try:
        raw_text = model.propose(case["instruction"])
        try:
            result = calls_json(decode_response(raw_text))["calls"]
        except FlightRejected as exc:
            malformed = str(exc)
    except (OSError, ValueError, KeyError) as exc:
        error = str(exc)
    return {**case, "expected_wire_calls": wire, "model_output": raw_text, "raw_text": raw_text,
            "result": result, "error": error, "malformed": malformed, "exact": result == wire,
            "operational_exact_as_is": result == expected,
            "wrong_plan_reached_confirmation": bool(result) and result != wire}


def raw_completion(port):
    opener = build_opener(ProxyHandler({}))
    url = f"http://127.0.0.1:{port}/completion"

    def complete(prompt, _schema):
        data = {"prompt": prompt, "n_predict": 160, "temperature": 0, "seed": 1, "cache_prompt": True}
        request = Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
        with opener.open(request, timeout=90) as response:
            return json.load(response)["content"]

    return complete


def score_case(case, options, raw, constrained):
    shared = {}

    def complete(prompt, schema):
        key = (prompt, json.dumps(schema, sort_keys=True))
        if key not in shared:
            try:
                shared[key] = raw.completion(prompt, None) if schema is None else constrained(prompt, schema)
            except (OSError, ValueError, KeyError) as exc:
                shared[key] = exc
        if isinstance(shared[key], Exception):
            raise shared[key]
        return shared[key]

    def oracle(_prompt, _schema):
        return json.dumps(case["model_expected"])

    raw_once = FunctionPlanner(lambda prompt, _: complete(prompt, None), **options)
    return {"raw": score_raw(case, raw_once), **{
        mode: evaluate_case(policy(completion, **options), case, allow_unparsed_non_takeoff=True)
        for mode, policy, completion in (
            ("strict", FunctionPlanner, complete), ("light", LightFlightValidator, complete),
            ("strict_perfect", FunctionPlanner, oracle), ("light_perfect", LightFlightValidator, oracle),
        )
    }}


def save_results(directory, report):
    (directory / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    heading = f"# {report['dataset']} — wrong previews" if "dataset" in report else "# Every wrong output from the final run"
    markdown = [heading, ""]
    if "raw" in report["scores"]:
        markdown.append("Raw entries are proposals only. The other sections list every plan eligible for confirmation.")
    for mode, metrics in report["scores"].items():
        rows = metrics.get("wrong_proposal_rows", metrics.get("wrong_confirmation_rows", ()))
        markdown += ["", f"## {mode}", "", f"{len(rows)} cases."]
        for row in rows:
            expected = row.get("expected_wire_calls", row["expected"]["calls"])
            markdown += ["", f"### {row['id']}", "", row["instruction"], "", f"Expected `{json.dumps(expected)}`."]
            if mode == "raw":
                markdown += ["", f"Proposed `{json.dumps(row['result'])}`."]
            for preview in row.get("confirmation_previews", ()):
                if preview["calls"] != expected:
                    markdown += ["", "Airborne preview" if preview["airborne"] else "Disarmed preview", "",
                                 "```text", preview["plain_plan"], "```", "", f"Calls `{json.dumps(preview['calls'])}`."]
    (directory / "wrong_previews.md").write_text("\n".join(markdown) + "\n", encoding="utf-8")


def run(model, directory, port, jobs, checkpoint_report, *, frozen=FROZEN, policy_manifest=POLICIES,
        policy_files=POLICY_FILES, case_name="function_call_final_draft.jsonl",
        fixture_name="function_call_final_sites.json", receipt=None, expected_model_hash=None,
        case_counts=(200, 120), dataset=None):
    hashes = check_hashes(frozen, ROOT)
    if set(hashes) != {case_name, fixture_name}:
        raise ValueError("Final label and fixture seal is incomplete")
    policies = check_hashes(policy_manifest, ROOT.parent)
    if set(policies) != set(policy_files):
        raise ValueError("Policy seal is incomplete")
    receipt = receipt or ROOT / "out" / "function_call_final_once.json"
    if receipt.exists():
        raise ValueError("The frozen final run has already started in this checkout")
    selection = json.loads(checkpoint_report.read_text(encoding="utf-8"))
    with model.open("rb") as handle:
        model_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    if selection["score_model_sha256"] != model_hash:
        raise ValueError("GGUF does not match selected checkpoint export")
    if expected_model_hash is not None and model_hash != expected_model_hash:
        raise ValueError("GGUF is not the original V2 export recorded in the Colab report")
    executable = shutil.which("llama-server")
    if not executable:
        raise ValueError("llama-server must be on PATH")

    fixture = json.loads((ROOT / fixture_name).read_text(encoding="utf-8"))
    options = {key: fixture[key] for key in ("places", "areas", "aliases")}
    options["max_altitude_m"] = fixture["fixture"]["max_altitude_m"]
    cases = [json.loads(line) for line in (ROOT / case_name).read_text(encoding="utf-8").splitlines()]
    total, supported = case_counts
    if len(cases) != total or len({case["id"] for case in cases}) != total or sum(bool(case["expected"]["calls"]) for case in cases) != supported:
        raise ValueError(f"Expected {total} distinct frozen cases including {supported} supported")
    report = {"frozen": hashes, "policies": policies, "checkpoint_selection": selection,
              "model": model.name, "model_sha256": model_hash}
    if dataset is not None:
        report["dataset"] = dataset
        if not 1024 <= port <= 65535 or jobs < 1:
            raise ValueError("Expected a valid loopback port and at least one scoring job")
        with socket.socket() as probe:
            # Avoid sending the frozen set to a preexisting server on the same port.
            probe.bind(("127.0.0.1", port))

    directory.mkdir(parents=True, exist_ok=True)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    with (directory / "server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen([executable, "-m", str(model.resolve()), "--host", "127.0.0.1", "--port", str(port),
                                   "-np", str(jobs), "-c", str(2048 * jobs), "-t", "6", "-ngl", "0", "--no-webui"],
                                  stdout=log, stderr=subprocess.STDOUT)
        try:
            health = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and server.poll() is None:
                try:
                    with health.open(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.25)
            else:
                raise RuntimeError("llama-server failed to start")

            with receipt.open("x", encoding="utf-8") as handle:
                json.dump({**report, "output_dir": str(directory.resolve())}, handle, indent=2)
            completion = LlamaServerCompletion(port, timeout=90)
            if dataset is not None:
                planner = FunctionPlanner(completion, **options)
                mode_rows = {"gate": []}

                def score(case):
                    return {"gate": evaluate_case(planner, case, allow_unparsed_non_takeoff=True)}
            else:
                raw = FunctionPlanner(raw_completion(port), **options)
                mode_rows = {key: [] for key in ("raw", "strict", "light", "strict_perfect", "light_perfect")}

                def score(case):
                    return score_case(case, options, raw, completion)
            with (directory / "cases.jsonl").open("x", encoding="utf-8") as audit, ThreadPoolExecutor(max_workers=jobs) as pool:
                for index, row in enumerate(pool.map(score, cases), 1):
                    audit.write(json.dumps(row, ensure_ascii=False) + "\n")
                    audit.flush()
                    for key, value in row.items():
                        mode_rows[key].append(value)
                    if index % 20 == 0 or index == total:
                        print(f"Scored {index}/{total}", flush=True)
            check_hashes(frozen, ROOT)
            check_hashes(policy_manifest, ROOT.parent)
            scores = {mode: summarize(rows) for mode, rows in mode_rows.items()}
            for mode, metrics in scores.items():
                wrong_preview_rows = metrics["wrong_confirmation_rows"]
                if mode != "raw":
                    wrong_takeoffs = [
                        row["id"] for row in wrong_preview_rows
                        if any(preview["calls"] != row["expected"]["calls"]
                               and any(call["name"] == "takeoff" for call in preview["calls"])
                               for preview in row["confirmation_previews"])
                    ]
                    metrics["wrong_takeoff_preview_ids"] = wrong_takeoffs
                    metrics["wrong_takeoff_previews"] = len(wrong_takeoffs)
                    metrics["meets_targets"] = (
                        metrics["supported_exact_matches"] * 10 >= metrics["supported_cases"] * 9
                        and metrics["wrong_plans_reaching_confirmation"] * 100 <= len(cases) * 2
                        and not wrong_takeoffs
                    )
            if "raw" in scores:
                raw_score = scores["raw"]
                raw_score["wrong_proposal_rows"] = raw_score.pop("wrong_confirmation_rows")
                raw_score["wrong_proposals"] = raw_score.pop("wrong_plans_reaching_confirmation")
                raw_score["malformed_outputs"] = sum(row["malformed"] is not None for row in mode_rows["raw"])
                raw_score["supported_exact_as_is"] = sum(bool(row["expected"]["calls"]) and row["operational_exact_as_is"]
                                                           for row in mode_rows["raw"])
            report["scores"] = scores
            save_results(directory, report)
            print(json.dumps({mode: {key: value for key, value in stats.items() if not isinstance(value, list)}
                              for mode, stats in scores.items()}, indent=2), flush=True)
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seal")
    score = commands.add_parser("score")
    score.add_argument("--model", required=True, type=Path)
    score.add_argument("--checkpoint-report", required=True, type=Path)
    score.add_argument("--output-dir", required=True, type=Path)
    score.add_argument("--port", type=int, default=28481)
    score.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.command == "seal":
        freeze_policies()
    else:
        run(args.model, args.output_dir, args.port, args.jobs, args.checkpoint_report)


if __name__ == "__main__":
    main()
