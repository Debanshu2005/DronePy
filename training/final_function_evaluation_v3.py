"""Score the approved new evaluation once with the original V2 GGUF."""

import argparse
from pathlib import Path

from training.final_function_evaluation import POLICY_FILES, ROOT, run


FROZEN = ROOT / "function_call_final_v3.sha256.json"
POLICIES = ROOT / "function_call_final_v3_policies.sha256.json"
V3_POLICY_FILES = (*POLICY_FILES, "training/final_function_evaluation_v3.py")
V2_MODEL_SHA256 = "5ecdd93afed9d2d8c684b4c7d2a500d3e1eea7dea7fc4e53dd7bfa10145044a7"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--checkpoint-report", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--port", type=int, default=28541)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if not FROZEN.is_file() or not POLICIES.is_file():
        parser.error("The new cases and policies must be approved and frozen before scoring")
    run(args.model, args.output_dir, args.port, args.jobs, args.checkpoint_report, frozen=FROZEN,
        policy_manifest=POLICIES, policy_files=V3_POLICY_FILES, case_name="function_call_final_v3_draft.jsonl",
        fixture_name="function_call_final_v3_sites.json", receipt=args.output_dir / "final_once.json",
        expected_model_hash=V2_MODEL_SHA256)


if __name__ == "__main__":
    main()
