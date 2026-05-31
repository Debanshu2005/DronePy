## Storage Layout

Use this layout to keep DronePy training artifacts under control.

Keep:

- `training/examples/`
  - small JSONL datasets
  - schema files
  - docs
- `training/finetune_lora.py`
- `training/merge_lora.py`
- `training/export_gguf.md`

Temporary or regenerable artifacts:

- `training/out/`
  - LoRA adapters
  - trainer checkpoints
  - merged HF model folders
  - temporary exports
- `tools/llama.cpp/`
  - copied local inference binaries

Deployable output:

- `models/`
  - keep only the final GGUF model you actively use

Recommended cleanup after a successful run:

1. Keep the adapter you want to compare against.
2. Delete old checkpoint folders from `training/out/`.
3. Delete merged HF model folders after GGUF quantization if you do not need to re-export.
4. Delete `f16` GGUF exports after producing the final quantized file.
5. Keep only one active deployable model in `models/`.

Typical flow:

1. Fine-tune into `training/out/tinydrone_lora_v2`
2. Merge into `training/out/tinydrone_merged_v2`
3. Export temporary `f16` GGUF
4. Quantize into `models/`
5. Remove temporary merged model and temporary `f16` GGUF if no longer needed

This keeps the repository small while preserving the files you actually use.
