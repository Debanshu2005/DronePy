## V4 Retraining

`v4` is the next failure-driven pass after the `v3` evaluation still scored `0/8`.

This round changes two things:

1. The planner schema is stricter:
   - enumerated task labels
   - lowercase device names
   - no extra top-level fields
   - no extra step-level fields
2. The failure-driven correction set is larger:
   - `training/examples/failure_driven_dataset_v4.jsonl`

### 1. Build the combined v4 dataset

```powershell
Get-Content training/examples/full_planner_dataset_v2.jsonl,training/examples/failure_driven_dataset_v3.jsonl,training/examples/failure_driven_dataset_v4.jsonl | Set-Content training/examples/full_planner_dataset_v4.jsonl
```

### 2. Evaluate the current model before retraining

```powershell
python training/evaluate_planner.py --config config.json --cases training/eval_prompts.jsonl --output logs/planner_eval_before_v4.json
```

### 3. Fine-tune v4

```powershell
python -X utf8 training/finetune_lora.py --dataset training/examples/full_planner_dataset_v4.jsonl --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --output-dir training/out/tinydrone_lora_v4 --batch-size 1 --grad-accum 16 --max-seq-length 512 --gradient-checkpointing --load-in-8bit
```

### 4. Merge

```powershell
python -X utf8 training/merge_lora.py --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --adapter-dir training/out/tinydrone_lora_v4/adapter --output-dir training/out/tinydrone_merged_v4
```

### 5. Convert to GGUF

```powershell
python .\llama.cpp\convert_hf_to_gguf.py D:\CityGrid\my-project\DronePy\training\out\tinydrone_merged_v4 --outfile D:\CityGrid\my-project\DronePy\training\out\drone_slm_v4-f16.gguf --outtype f16
```

### 6. Quantize

```powershell
& "C:\Users\Debanshu\AppData\Local\Microsoft\WinGet\Packages\ggml.llamacpp_Microsoft.Winget.Source_8wekyb3d8bbwe\llama-quantize.exe" training\out\drone_slm_v4-f16.gguf models\drone_slm-q4_k_m-v4.gguf Q4_K_M
```

### 7. Point config at v4

Set:

- `planner.model_path = models/drone_slm-q4_k_m-v4.gguf`

### 8. Re-evaluate

```powershell
python training/evaluate_planner.py --config config.json --cases training/eval_prompts.jsonl --output logs/planner_eval_after_v4.json
```

### V4 success criteria

The target is not perfection yet.

A meaningful improvement would be:

- emergency case passes
- missing-camera abort case passes
- no prompt text leaked into warnings
- no uppercase `FC`
- no extra fields like `recommendation`
- cleaner `task` labels
