"""Export the checkpoint with minimum loss on the independent validation set."""

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

from training.final_function_evaluation import ROOT, text_hash


def export(training_output, base_model, output, converter):
    settings = dict(line.split("=", 1) for line in
                    (training_output / "training_summary.txt").read_text(encoding="utf-8").splitlines())
    if int(settings["examples"]) != 4000 or int(settings["validation_examples"]) != 72:
        raise ValueError("Expected training on 4,000 rows and 72 separate checkpoint-validation rows")
    checkpoints = sorted(training_output.glob("checkpoint-*"), key=lambda path: int(path.name.split("-")[-1]))
    last = json.loads((checkpoints[-1] / "trainer_state.json").read_text(encoding="utf-8"))
    if last["global_step"] != last["max_steps"] or not math.isclose(last["epoch"], float(settings["epochs"])):
        raise ValueError("Training did not reach the configured end")
    candidates = sorted((entry["eval_loss"], entry["step"]) for entry in last["log_history"] if "eval_loss" in entry)
    if len(candidates) < 2 or any(not math.isfinite(loss) for loss, _ in candidates):
        raise ValueError("Expected finite validation losses for multiple checkpoints")
    best_loss, best_step = candidates[0]
    adapter = training_output / f"checkpoint-{best_step}"
    if Path(settings["best_model_checkpoint"]).name != adapter.name or not math.isclose(
        float(settings["best_validation_loss"]), best_loss
    ):
        raise ValueError("Selected validation checkpoint differs from trainer selection")

    output.mkdir(parents=True, exist_ok=False)
    merged, f16, q4 = output / "merged", output / "trained-f16.gguf", output / "trained-q4_k_m.gguf"
    quantizer = shutil.which("llama-quantize")
    if not quantizer:
        raise ValueError("llama-quantize must be on PATH")
    subprocess.run([sys.executable, str(ROOT / "merge_lora.py"), "--base-model", str(base_model),
                    "--adapter-dir", str(adapter), "--output-dir", str(merged)], check=True)
    subprocess.run([sys.executable, str(converter), str(merged), "--outfile", str(f16), "--outtype", "f16"], check=True)
    subprocess.run([quantizer, str(f16), str(q4), "Q4_K_M"], check=True)
    with q4.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    report = {"criterion": "lowest independent validation completion loss, earliest step breaks ties",
              "base_model": str(base_model), "train_rows": int(settings["examples"]),
              "training_sha256": text_hash(Path(settings["dataset"])), "validation_rows": int(settings["validation_examples"]),
              "validation_sha256": text_hash(Path(settings["validation_dataset"])),
              "epochs": float(settings["epochs"]), "optimizer_steps": last["global_step"],
              "checkpoint_candidates": [{"step": step, "validation_loss": loss} for loss, step in sorted(candidates, key=lambda item: item[1])],
              "selected_step": best_step, "selected_validation_loss": best_loss, "score_model_sha256": digest}
    (output / "checkpoint_selection.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-output", type=Path, required=True)
    parser.add_argument("--base-model", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--converter", type=Path, default=ROOT.parent / "llama.cpp" / "convert_hf_to_gguf.py")
    args = parser.parse_args()
    export(args.training_output, args.base_model, args.output_dir, args.converter)


if __name__ == "__main__":
    main()
