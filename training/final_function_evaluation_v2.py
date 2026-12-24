"""Run the approved V2 final once using the sealed evaluation policies."""

import argparse
from pathlib import Path

from training.final_function_evaluation import POLICY_FILES, ROOT, run


FROZEN = ROOT / "function_call_final_v2.sha256.json"
POLICIES = ROOT / "function_call_final_v2_policies.sha256.json"
V2_POLICY_FILES = (*POLICY_FILES, "training/final_function_evaluation_v2.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--checkpoint-report", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--port", type=int, default=28541)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if not FROZEN.is_file() or not POLICIES.is_file():
        parser.error("The V2 cases and comparison policies must be approved and frozen before scoring")
    run(args.model, args.output_dir, args.port, args.jobs, args.checkpoint_report, frozen=FROZEN,
        policy_manifest=POLICIES, policy_files=V2_POLICY_FILES, case_name="function_call_final_v2_draft.jsonl",
        fixture_name="function_call_final_v2_sites.json", receipt=args.output_dir / "final_once.json")


if __name__ == "__main__":
    main()
