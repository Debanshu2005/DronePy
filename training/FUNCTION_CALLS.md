# Function-call SLM

Review [the 248 frozen instructions and expected calls](function_calls_holdout.jsonl). The holdout digest uses UTF-8 text with LF newlines. `training.function_calls generate` verifies this digest before generating training examples and fails if normalized training text overlaps the holdout. The validator also checks the response against the same function registry used by the flight runtime.

The application rejects negations, questions, and conditions in code, then tries `grounded_calls` first. If the phrase is outside the grounded grammar, the GGUF can propose schema-constrained `calls`. An empty array rejects the request. The application checks saved names, settings, and flight safety before showing the proposed actions in plain words. Schema and flight safety checks cannot establish that a fallback matched the operator's intent. Exact `stop`, `land`, and `rtl` use the deterministic command path while model inference is running.

The initial [GGUF evaluation](function_calls_evaluation.json) records the previous strict-grounding policy. Exact match means the full ordered list with matching arguments. Rejection accuracy is computed on expected empty plans. In the historical results, wrong motion means a nonempty valid function list different from the expected result. In the current [confirmation evaluation](function_calls_confirmation_evaluation.json), an incorrect plan is counted only if it reaches `FlightManager.prepare` successfully and would be shown for confirmation. The evaluator uses synthetic telemetry, scores rejected requests in both grounded and airborne states, and never confirms a plan.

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
python -B -m training.function_calls evaluate --model training/out/function_calls-q4_k_m.gguf --output training/out/function_calls_confirmation_evaluation.json --jobs 4
```

For simulator use, start `llama-server -m training/out/function_calls-q4_k_m.gguf --host 127.0.0.1 --port 28080` and pass `--slm-port 28080` to `python -m dronepy` or `python -m dronepy.fleet`. The evaluation command can start and stop its own localhost llama.cpp instance and does not open a simulator connection. [llama.cpp completion API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
