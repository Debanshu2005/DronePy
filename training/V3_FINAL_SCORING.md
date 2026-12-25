# One-time scoring with the original V2 model

The V3 and external AI-written sets are approved and sealed separately. Both use the V3 site fixture, the same flight gate and the original V2 GGUF with SHA-256 `5ecdd93afed9d2d8c684b4c7d2a500d3e1eea7dea7fc4e53dd7bfa10145044a7`.

The label review found no conflicts with the two approved policies. V3's eight question cases ask for survey-duration information. V3 has no case that asks the aircraft to hold until the operator's next command. The scoring labels preserve the operator's approved intent, including the external set's polite requests and hold-until-command example.

| Set | Supported requests | Expected rejections | Report directory |
| --- | ---: | ---: | --- |
| V3 final | 120 | 80 | `v3` |
| External AI-written | 63 | 37 | `external-ai` |

Use the freeze commit as the scoring checkout. Set `--model` to the original V2 GGUF and `--checkpoint-report` to its Colab `checkpoint_selection.json`. Make the original llama.cpp `llama-server` available on PATH. Use the same persistent output parent for both commands.

```text
python -m training.final_function_evaluation_v3 --dataset v3 --model /path/to/v2.gguf --checkpoint-report /path/to/checkpoint_selection.json --output-dir /path/to/persistent/final-results
python -m training.final_function_evaluation_v3 --dataset external-ai --model /path/to/v2.gguf --checkpoint-report /path/to/checkpoint_selection.json --output-dir /path/to/persistent/final-results
```

Each run writes its own `final_once.json`, `cases.jsonl`, `report.json`, and `wrong_previews.md`. Keep the receipts. The report counts supported exact matches and correct rejections. The Markdown file contains every wrong confirmation preview and its expected calls. Commands are never dispatched by this scorer.
