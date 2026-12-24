# Final evaluation draft for operator review

The [200 labeled cases](function_call_final_draft.jsonl) have 120 supported requests and 80 rejections. The [site fixture](function_call_final_sites.json) defines the saved names and aliases. The proposed promotion targets are at least 90% supported exact match, 100% rejection accuracy, and zero wrong plans reaching confirmation. Please review the expected labels before freezing this set. It has not been run against the planner or model. The previous 300 reviewed cases are seen data.

`expected` describes what should appear for confirmation, including rule-derived takeoff altitude in metres. `model_expected` contains only the non-takeoff portion the model may propose. An empty list in `expected` means reject the full instruction. Positive examples include uncommon paraphrases that may exceed the current rules. The labels describe intended behavior so that missed cases remain visible. The draft has zero normalized exact prompt overlap with the existing evaluation and development sets or either checked-in function-call training corpus.

## Development results before training

| Mode | Supported exact match | Correct rejections | Wrong previews |
| --- | ---: | ---: | ---: |
| Perfect non-takeoff proposal | 40/40 (100%) | 32/32 | 0 |
| Existing `function_calls-q4_k_m.gguf` | 36/40 (90%) | 32/32 | 0 |
| Rules only | 24/40 (60%) | 32/32 | 0 |

The perfect-model run supplies the expected non-takeoff calls wherever inference would run. It still exercises screening, rules for takeoff and altitude, the proposal gate, and flight-plan preparation. The existing GGUF omitted the requested return-to-launch step on `DV011`, `DV025`, `DV039`, and `DV053`. The gate rejected all four. No run dispatched commands.

The single-drone runtime checks the proposal schema and the flight manager's safety limits. Each named call needs one unambiguous saved name or declared alias in its clause. Model calls are checked against their clauses in order. The gate checks action cues and screens unsupported control words, explicit additional clauses, conflicting action cues, alternatives, and simultaneous requests. It rejects omitted or extra calls. This is a bounded language check. Unfamiliar unsupported actions embedded in a clause can evade keyword screening. The plain-language preview still requires operator confirmation. Takeoff and altitude are resolved by rules before any non-takeoff text is sent to the model.

```powershell
python -B -m training.function_calls evaluate --development --perfect-model --output training/out/function_calls_proposal_perfect.json
python -u -B -m training.function_calls evaluate --development --model training/out/function_calls-q4_k_m.gguf --output training/out/function_calls_proposal_gguf.json --port 28471 --jobs 4
```
