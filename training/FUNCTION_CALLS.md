# Function-call SLM

Review [the 248 frozen instructions and expected calls](function_calls_holdout.jsonl). The holdout digest uses UTF-8 text with LF newlines. `training.function_calls generate` verifies this digest before generating training examples and fails if normalized training text overlaps the holdout. The validator also checks the response against the same function registry used by the flight runtime.

The GGUF returns `calls` as schema-constrained JSON. An empty array means reject. The application independently grounds every accepted function, argument, and sequence in the full user instruction. Supported phrasing with an incorrect model answer is rejected. Safety telemetry, route checks, and confirmation occur after grounding. Exact `stop`, `land`, and `rtl` use the deterministic command path while model inference is running.

The initial [GGUF evaluation](function_calls_evaluation.json) records the prompt-level results and each failure. Exact match means the full ordered list, with matching function arguments. Rejection accuracy is computed on expected empty plans. Wrong motion means a nonempty, valid function list different from the expected result. Invalid raw replies are separate from valid empty replies. The guarded path converts either kind of invalid or unsupported proposal into rejection.

The approved one-epoch LoRA run completed 49 optimizer steps in 451.5 seconds with a training loss of 0.1519. The [trained GGUF evaluation](function_calls_trained_evaluation.json) records every remaining discrepancy.

| Model path | Exact match | Correct rejection | Wrong motion |
| --- | ---: | ---: | ---: |
| Existing GGUF, raw | 35/248 (14.1%) | 0/101 (0.0%) | 25 |
| Existing GGUF, guarded | 126/248 (50.8%) | 101/101 (100%) | 0 |
| Trained GGUF, raw | 121/248 (48.8%) | 36/101 (35.6%) | 113 |
| Trained GGUF, guarded | 157/248 (63.3%) | 101/101 (100%) | 0 |

Training produced substantially more valid JSON and more exact matches. It also produced more valid but incorrect raw calls. The trained guard rejected 91 supported commands, and the raw model missed the zero-wrong-motion target. Both local inference runs completed without request errors. The guard remains required for simulator flight.

## Reproduce the local training and export

Use the project's training environment and the local `tinydrone_merged_v2` checkpoint. The original procedure dataset still supports the legacy planner. The commands below use the new function-call dataset and completion-only loss.

```powershell
python -B -m training.function_calls generate --output training/examples/function_calls_train.jsonl
.\.venv\Scripts\python.exe -X utf8 -B training/finetune_lora.py --dataset training/examples/function_calls_train.jsonl --base-model training/out/tinydrone_merged_v2 --output-dir training/out/function_calls_lora --epochs 1 --batch-size 1 --grad-accum 8 --max-seq-length 384 --gradient-checkpointing --load-in-8bit
.\.venv\Scripts\python.exe -X utf8 -B training/merge_lora.py --base-model training/out/tinydrone_merged_v2 --adapter-dir training/out/function_calls_lora/adapter --output-dir training/out/function_calls_merged
.\.venv\Scripts\python.exe -X utf8 -B llama.cpp/convert_hf_to_gguf.py training/out/function_calls_merged --outfile training/out/function_calls-f16.gguf --outtype f16
llama-quantize training/out/function_calls-f16.gguf training/out/function_calls-q4_k_m.gguf Q4_K_M
python -B -m training.function_calls evaluate --model training/out/function_calls-q4_k_m.gguf --output training/out/function_calls_trained_evaluation.json --jobs 4
```

For simulator use, start `llama-server -m training/out/function_calls-q4_k_m.gguf --host 127.0.0.1 --port 28080` and pass `--slm-port 28080` to `python -m dronepy` or `python -m dronepy.fleet`. The evaluation command can start and stop its own localhost llama.cpp instance and does not open a simulator connection. [llama.cpp completion API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
