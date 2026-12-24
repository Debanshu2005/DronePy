"""Fine-tune a small planner model with LoRA on DronePy JSONL mission data."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

if __package__:
    from .planner_dataset import build_prompt, format_supervised_text, load_jsonl
else:
    from planner_dataset import build_prompt, format_supervised_text, load_jsonl


CHECKPOINT_STATE_FILES = ("trainer_state.json", "adapter_model.safetensors", "optimizer.pt", "scheduler.pt", "rng_state.pth")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LoRA fine-tuning for DronePy planner models")
    parser.add_argument("--dataset", required=True, help="Path to planner training JSONL")
    validation = parser.add_mutually_exclusive_group()
    validation.add_argument("--validation-dataset", help="Independent validation JSONL for checkpoint selection")
    validation.add_argument("--validation-pattern-fraction", type=float, help="Hold out entire sentence patterns")
    parser.add_argument("--checkpoint-steps", type=int, help="Evaluate and save after this many optimizer steps")
    parser.add_argument("--recovery-steps", type=int, help="Save resumable checkpoints between epoch evaluations")
    parser.add_argument("--resume-from-checkpoint", help="Resume a complete checkpoint by path, or use 'latest'")
    parser.add_argument("--checkpoint-limit", type=int, help="Maximum number of saved checkpoints to retain")
    parser.add_argument("--smoke-rows", type=int, help="Cap training and validation row counts after splitting")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--base-model", required=True, help="Base Hugging Face causal LM")
    parser.add_argument("--output-dir", required=True, help="Directory for LoRA checkpoints")
    parser.add_argument("--epochs", type=int, default=3, help="Training epochs")
    parser.add_argument("--learning-rate", type=float, default=2e-4, help="LoRA learning rate")
    parser.add_argument("--batch-size", type=int, default=1, help="Per-device train batch size")
    parser.add_argument("--grad-accum", type=int, default=16, help="Gradient accumulation steps")
    parser.add_argument("--max-seq-length", type=int, default=512, help="Tokenizer truncation length")
    parser.add_argument("--fp16", action="store_true", help="Enable fp16 training when CUDA is available")
    parser.add_argument(
        "--gradient-checkpointing",
        action="store_true",
        help="Enable gradient checkpointing to reduce VRAM usage",
    )
    parser.add_argument("--load-in-8bit", action="store_true", help="Load the base model in 8-bit mode")
    parser.add_argument("--load-in-4bit", action="store_true", help="Load the base model in 4-bit mode")
    return parser.parse_args()


def build_model_kwargs(args: argparse.Namespace, torch_module: Any, transformers_module: Any) -> dict[str, Any]:
    """Build memory-aware model loading kwargs for small-GPU LoRA training."""
    kwargs: dict[str, Any] = {"low_cpu_mem_usage": True}
    if torch_module.cuda.is_available():
        kwargs["device_map"] = "auto"
        if args.fp16:
            kwargs["dtype"] = torch_module.float16
    if args.load_in_4bit:
        kwargs["quantization_config"] = transformers_module.BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch_module.float16,
        )
    elif args.load_in_8bit:
        kwargs["quantization_config"] = transformers_module.BitsAndBytesConfig(load_in_8bit=True)
    return kwargs


def sentence_pattern(example):
    """Ignore saved names, numeric values, punctuation and routine courtesy wrappers."""
    text = example["instruction"].casefold().replace("’", "'").strip()
    aliases = example.get("aliases", {})
    labels = sorted(((name.casefold(), kind) for kind in ("places", "areas")
                     for name in (*example.get(kind, ()), *aliases.get(kind, {}))),
                    key=lambda item: (-len(item[0]), item))
    for name, kind in labels:
        text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", f" {kind}_slot ", text)
    text = re.sub(r"(?<!\w)[+-]?\d+(?:[.,]\d+)?(?!\d)", " number_slot ", text)
    text = re.sub(r"\b(?:m|metres?|meters?|ft|foot|feet)\b", " distance_unit ", text)
    text = re.sub(r"\b(?:forward|backwards?|left|right|up|down)\b", " direction_slot ", text)
    text = re.sub(r"\band\s+then\b|;\s*(?:then\s+)?", " then ", text)
    text = re.sub(r"^(?:please\b|i (?:want|need) you to\b|go ahead and\b)[ ,]*", "", text)
    return " ".join(re.findall(r"\w+", text))


def split_by_pattern(examples, fraction, seed):
    if not 0 < fraction < 1:
        raise ValueError("Validation pattern fraction must be between zero and one")
    groups = defaultdict(list)
    for index, example in enumerate(examples):
        groups[sentence_pattern(example)].append(index)
    if len(groups) < 2:
        raise ValueError("At least two sentence patterns are needed for a grouped split")
    patterns = sorted(groups)
    random.Random(seed).shuffle(patterns)
    target = max(1, round(len(examples) * fraction))
    held = []
    for pattern in patterns[:-1]:
        held.extend(groups[pattern])
        if len(held) >= target:
            break
    held = set(held)
    return [index for index in range(len(examples)) if index not in held], sorted(held)


def text_sha256(path):
    return hashlib.sha256(Path(path).read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def has_checkpoint_state(checkpoint):
    return all(path.is_file() and path.stat().st_size > 0
               for path in (checkpoint / name for name in CHECKPOINT_STATE_FILES))


def is_complete_checkpoint(checkpoint):
    return (checkpoint / "checkpoint_complete.json").is_file() and has_checkpoint_state(checkpoint)


def choose_resume(output, requested):
    if not requested:
        return None
    if requested == "latest":
        checkpoints = [path for path in output.glob("checkpoint-*") if path.name[11:].isdigit()
                       and is_complete_checkpoint(path)]
        return str(max(checkpoints, key=lambda path: int(path.name[11:]))) if checkpoints else None
    checkpoint = Path(requested)
    if not is_complete_checkpoint(checkpoint):
        raise ValueError(f"Checkpoint needs a completed training-state marker: {checkpoint}")
    if checkpoint.resolve().parent != output.resolve():
        raise ValueError("Resume from a checkpoint in this run's output directory")
    return str(checkpoint)


def main() -> None:
    args = parse_args()
    try:
        from datasets import Dataset
        from peft import LoraConfig, prepare_model_for_kbit_training
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoTokenizer, TrainerCallback, set_seed
        from trl import SFTConfig, SFTTrainer
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            "Missing training dependencies. Install datasets, transformers, peft, accelerate, trl, and torch."
        ) from exc

    examples = load_jsonl(args.dataset)
    if not examples:
        raise SystemExit("Dataset is empty.")
    set_seed(args.seed)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    train_indices = list(range(len(examples)))
    validation = load_jsonl(args.validation_dataset) if args.validation_dataset else []
    validation_indices = list(range(len(validation)))
    if args.validation_pattern_fraction is not None:
        train_indices, validation_indices = split_by_pattern(examples, args.validation_pattern_fraction, args.seed)
        validation = [examples[index] for index in validation_indices]
    if args.smoke_rows is not None:
        if args.smoke_rows < 1 or not validation:
            raise ValueError("A smoke run needs a positive row cap and validation data")
        train_indices = train_indices[:args.smoke_rows]
        validation = validation[:args.smoke_rows]
        validation_indices = validation_indices[:args.smoke_rows]
    examples = [examples[index] for index in train_indices]
    function_calls = "places" in examples[0]
    if any(("places" in example) != function_calls for example in examples):
        raise SystemExit("Use a single planner response format in each training run")
    def prepare(rows):
        if any(("places" in example) != function_calls for example in rows):
            raise SystemExit("Training and validation need the same response format")
        if function_calls:
            return Dataset.from_list([
                {"prompt": build_prompt(example), "completion": "\n" + json.dumps(example["response"], separators=(",", ":"))}
                for example in rows
            ])
        return Dataset.from_list([{"text": format_supervised_text(example)} for example in rows])

    if args.validation_dataset and not validation:
        raise SystemExit("Validation dataset is empty")
    if args.checkpoint_steps and not validation:
        raise SystemExit("--checkpoint-steps requires validation data")
    if args.recovery_steps and (args.checkpoint_steps or args.recovery_steps < 1):
        raise SystemExit("--recovery-steps requires the epoch schedule and a positive interval")
    schedule = "steps" if args.checkpoint_steps else "epoch"
    settings = {key: value for key, value in vars(args).items() if key not in {"output_dir", "resume_from_checkpoint"}}
    manifest = {"settings": settings, "dataset_sha256": text_sha256(args.dataset),
                "validation_sha256": text_sha256(args.validation_dataset) if args.validation_dataset else None,
                "train_indices": train_indices, "validation_indices": validation_indices}
    manifest_path = output_dir / "training_split.json"
    if manifest_path.exists():
        if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
            raise ValueError("The run configuration or data changed. Use a new output directory")
    else:
        pending = manifest_path.with_suffix(".tmp")
        pending.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        pending.replace(manifest_path)
    resume = choose_resume(output_dir, args.resume_from_checkpoint)
    if not resume and args.resume_from_checkpoint is None and list(output_dir.glob("checkpoint-*")):
        raise ValueError("Checkpoints already exist. Resume the run or choose a new output directory")

    class CompleteCheckpoint(TrainerCallback):
        def on_step_end(self, args, state, control, **kwargs):
            if recovery_steps and state.global_step % recovery_steps == 0:
                control.should_save = True

        def on_save(self, args, state, control, **kwargs):
            if args.should_save:
                checkpoint = output_dir / f"checkpoint-{state.global_step}"
                if has_checkpoint_state(checkpoint):
                    pending = checkpoint / "checkpoint_complete.tmp"
                    pending.write_text(json.dumps({"step": state.global_step, "epoch": state.epoch}), encoding="utf-8")
                    pending.replace(checkpoint / "checkpoint_complete.json")

    recovery_steps = args.recovery_steps

    tokenizer = AutoTokenizer.from_pretrained(args.base_model, use_fast=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model_kwargs = build_model_kwargs(args, torch, transformers)
    model = AutoModelForCausalLM.from_pretrained(args.base_model, **model_kwargs)
    if args.load_in_8bit or args.load_in_4bit:
        model = prepare_model_for_kbit_training(model)
    if args.gradient_checkpointing:
        model.config.use_cache = False

    peft_config = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )

    training_args = SFTConfig(
        output_dir=str(output_dir),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.learning_rate,
        optim="paged_adamw_32bit" if (args.load_in_8bit or args.load_in_4bit) else "adamw_torch",
        logging_steps=10,
        save_strategy=schedule,
        eval_strategy=schedule if validation else "no",
        save_steps=args.checkpoint_steps or 500,
        save_total_limit=args.checkpoint_limit,
        eval_steps=args.checkpoint_steps,
        per_device_eval_batch_size=args.batch_size,
        load_best_model_at_end=bool(validation),
        metric_for_best_model="eval_loss" if validation else None,
        greater_is_better=False if validation else None,
        bf16=False,
        fp16=bool(args.fp16 and torch.cuda.is_available()),
        gradient_checkpointing=args.gradient_checkpointing,
        gradient_checkpointing_kwargs={"use_reentrant": False} if args.gradient_checkpointing else None,
        seed=args.seed,
        data_seed=args.seed,
        max_length=args.max_seq_length,
        dataset_text_field="text",
        completion_only_loss=True if function_calls else None,
        report_to=[],
    )

    trainer = SFTTrainer(
        model=model,
        train_dataset=prepare(examples),
        eval_dataset=prepare(validation) if validation else None,
        processing_class=tokenizer,
        peft_config=peft_config,
        args=training_args,
        callbacks=[CompleteCheckpoint()],
    )

    if training_args.fp16:
        # TRL quantized PEFT setup may cast trainable weights to BF16. The FP16 scaler expects FP32 adapters.
        for parameter in trainer.model.parameters():
            if parameter.requires_grad:
                parameter.data = parameter.data.float()
    trainer.train(resume_from_checkpoint=resume)
    trainer.save_model(str(output_dir / "adapter"))
    tokenizer.save_pretrained(str(output_dir / "adapter"))

    summary_path = output_dir / "training_summary.txt"
    summary_path.write_text(
        "\n".join(
            [
                f"dataset={args.dataset}",
                f"base_model={args.base_model}",
                f"examples={len(examples)}",
                f"validation_dataset={args.validation_dataset}",
                f"validation_examples={len(validation)}",
                f"validation_pattern_fraction={args.validation_pattern_fraction}",
                f"seed={args.seed}",
                f"best_model_checkpoint={trainer.state.best_model_checkpoint}",
                f"best_validation_loss={trainer.state.best_metric}",
                f"epochs={args.epochs}",
                f"learning_rate={args.learning_rate}",
                f"batch_size={args.batch_size}",
                f"grad_accum={args.grad_accum}",
                f"fp16={bool(args.fp16 and torch.cuda.is_available())}",
                f"gradient_checkpointing={args.gradient_checkpointing}",
                f"load_in_8bit={args.load_in_8bit}",
                f"load_in_4bit={args.load_in_4bit}",
            ]
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
