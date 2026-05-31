## V3 Retraining

The current `v2` model is wired correctly but still fails several semantic planner checks.

Use the failure-driven dataset to teach the model the exact behaviors it missed:

- emergency `rtl` instead of extra flight steps
- `abort` for missing required payloads
- lowercase `fc` device naming
- tighter task naming
- cleaner warning behavior
- less noisy `rtl` params

### 1. Build a combined v3 dataset

PowerShell:

```powershell
Get-Content training/examples/full_planner_dataset_v2.jsonl,training/examples/failure_driven_dataset_v3.jsonl | Set-Content training/examples/full_planner_dataset_v3.jsonl
```

### 2. Evaluate the current model before retraining

```powershell
python training/evaluate_planner.py --config config.json --cases training/eval_prompts.jsonl --output logs/planner_eval_before_v3.json
```

### 3. Fine-tune v3

```powershell
python -X utf8 training/finetune_lora.py --dataset training/examples/full_planner_dataset_v3.jsonl --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --output-dir training/out/tinydrone_lora_v3 --batch-size 1 --grad-accum 16 --max-seq-length 512 --gradient-checkpointing --load-in-8bit
```

### 4. Merge

```powershell
python -X utf8 training/merge_lora.py --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --adapter-dir training/out/tinydrone_lora_v3/adapter --output-dir training/out/tinydrone_merged_v3
```

### 5. Convert and quantize

```powershell
python .\llama.cpp\convert_hf_to_gguf.py D:\CityGrid\my-project\DronePy\training\out\tinydrone_merged_v3 --outfile D:\CityGrid\my-project\DronePy\training\out\drone_slm_v3-f16.gguf --outtype f16
```

```powershell
& "C:\Users\Debanshu\AppData\Local\Microsoft\WinGet\Packages\ggml.llamacpp_Microsoft.Winget.Source_8wekyb3d8bbwe\llama-quantize.exe" training\out\drone_slm_v3-f16.gguf models\drone_slm-q4_k_m-v3.gguf Q4_K_M
```

### 6. Point config at v3

Set:

- `planner.model_path = models/drone_slm-q4_k_m-v3.gguf`

### 7. Re-evaluate

```powershell
python training/evaluate_planner.py --config config.json --cases training/eval_prompts.jsonl --output logs/planner_eval_after_v3.json
```

The goal is not just valid JSON.
The goal is fewer semantic failures in:

- task naming
- emergency behavior
- missing-sensor refusal
- warning cleanliness
- action ordering
- param correctness
