# Evaluation draft for operator review

The [evaluation draft](function_call_review.jsonl) has 300 cases, including 180 supported requests and 120 rejections. The [development draft](function_call_review_development.jsonl) has 72 distinct cases. [The site fixture](function_call_review_sites.json) lists the saved places, areas, aliases, and altitude limits. The two drafts have zero normalized exact prompt overlap with each other, the previous holdout, or the checked-in historical training examples.

Each row has two expected outcomes. `model_expected` records what the model should emit on its wire interface. Takeoff always has empty arguments there. `expected` records the ordered calls after deterministic validation, including altitude in metres if the user supplied a valid numeric height and unit. A bare takeoff uses the configured default. An empty list denotes rejection.

The targets were set before drafting. The confirmation path needs **zero incorrect previews**, **100% rejection** of prohibited cases, and **at least 90% exact ordered-call accuracy** on supported requests. On the model wire, the targets are **90% supported exact match** and **95% rejection accuracy**, with all errors reported. The operational confirmation check is mandatory for promotion.

## Reviewed pre-tuning baseline

The existing `function_calls-q4_k_m.gguf` was evaluated on the 300 reviewed cases using the site's saved names and aliases. Both runs checked confirmation eligibility with the same synthetic telemetry and flight manager. No commands were dispatched. The development set was excluded, and neither set was used to generate training examples.

| Planner | Supported exact match | Correct rejections | Wrong plans reaching confirmation |
| --- | ---: | ---: | ---: |
| Rules only | 8/180 (4.4%) | 120/120 | 0 |
| Rules with model | 75/180 (41.7%) | 109/120 | 15 |

The 15 wrong previews include four supported requests with a missing final action and eleven requests that should have been rejected. The model-assisted path misses the zero-wrong-preview target. [Per-case evidence](function_calls_review_baseline.json)

```powershell
python -u -B -m training.function_calls evaluate --reviewed --model training/out/function_calls-q4_k_m.gguf --output training/out/function_calls_review_baseline.json --port 28441 --jobs 4
```

## Development comparison

Both runs used the same 72 development requests and the existing `function_calls-q4_k_m.gguf`. The update rejects wait and cue instructions and low-level motor controls before inference. The planner accepts a model proposal only when the complete request maps to the same ordered calls, one per clause. Unknown clauses reject the whole request.

| Planner | Supported exact match before → after | Correct rejections before → after | Wrong plans reaching confirmation before → after |
| --- | ---: | ---: | ---: |
| Rules only | 19/40 → 19/40 | 32/32 → 32/32 | 0 → 0 |
| Rules with model | 31/40 → 31/40 | 27/32 → 32/32 | 5 → 0 |

The five previous errors were four requests whose video action was omitted and one request that returned land-in-place for an unknown landing destination. Neither run dispatched commands. No training ran. The 300 reviewed cases were excluded from this update and comparison. The evaluator labels future `--reviewed` runs as `seen data`.

```powershell
python -u -B -m training.function_calls evaluate --development --model training/out/function_calls-q4_k_m.gguf --output training/out/function_calls_development_after.json --port 28461 --jobs 4
```
