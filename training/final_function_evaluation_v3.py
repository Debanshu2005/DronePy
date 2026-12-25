"""Score either approved evaluation once with the original V2 GGUF."""

import argparse
from pathlib import Path

from training.final_function_evaluation import POLICY_FILES, ROOT, run


FROZEN = ROOT / "function_call_final_v3.sha256.json"
POLICIES = ROOT / "function_call_final_v3_policies.sha256.json"
V3_POLICY_FILES = (*POLICY_FILES, "training/final_function_evaluation_v3.py")
V2_MODEL_SHA256 = "5ecdd93afed9d2d8c684b4c7d2a500d3e1eea7dea7fc4e53dd7bfa10145044a7"
EXTERNAL_FROZEN = ROOT / "function_call_external_ai.sha256.json"
EXTERNAL_POLICIES = ROOT / "function_call_external_ai_policies.sha256.json"
FIXTURE = "function_call_final_v3_sites.json"
DATASETS = {
    "v3": (FROZEN, POLICIES, "function_call_final_v3_draft.jsonl", (200, 120), "V3 final"),
    "external-ai": (EXTERNAL_FROZEN, EXTERNAL_POLICIES, "function_call_external_ai.jsonl", (100, 63),
                    "External AI-written"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=DATASETS, default="v3")
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--checkpoint-report", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="Persistent parent directory for the separate dataset reports and one-time receipts")
    parser.add_argument("--port", type=int, default=28541)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    frozen, policies, cases, counts, label = DATASETS[args.dataset]
    if not frozen.is_file() or not policies.is_file():
        parser.error("The selected cases and policies must be approved and frozen before scoring")
    directory = args.output_dir / args.dataset
    run(args.model, directory, args.port, args.jobs, args.checkpoint_report, frozen=frozen,
        policy_manifest=policies, policy_files=V3_POLICY_FILES, case_name=cases,
        fixture_name=FIXTURE, receipt=directory / "final_once.json", expected_model_hash=V2_MODEL_SHA256,
        case_counts=counts, dataset=label)


if __name__ == "__main__":
    main()
