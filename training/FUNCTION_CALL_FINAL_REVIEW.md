# Frozen final function-call evaluation

The operator-approved [200 labeled cases](function_call_final_draft.jsonl) have 120 supported requests and 80 rejections. The [site fixture](function_call_final_sites.json) defines saved names and aliases. Both files were [frozen by SHA-256](function_call_final.sha256.json) before training. The promotion targets are at least 90% supported exact match, 100% rejection accuracy, and zero wrong plans reaching confirmation. The previous 300 reviewed cases are seen data.

`expected` describes what should appear for confirmation, including rule-derived takeoff altitude in metres. `model_expected` contains only the non-takeoff portion the model may propose. An empty list in `expected` means reject the full instruction. Positive examples include uncommon paraphrases that may exceed the current rules. The labels describe intended behavior so that missed cases remain visible. The final set has zero normalized exact prompt overlap with the existing evaluation and development sets or either checked-in function-call training corpus.

## Checkpoint selection and final scoring

The [Colab notebook](colab_train.ipynb) starts from Qwen/Qwen3-0.6B and holds out entire sentence patterns from the 4,000-example synthetic corpus. With seed 4519, 3,498 rows train the adapter and 502 held-out rows select the checkpoint by minimum validation completion loss. The checkpoint and validation history stay on Drive. The notebook exports the selected checkpoint to Q4_K_M GGUF before enabling the final scoring cell.

The [policy seal](function_call_final_policies.sha256.json) records the strict and light validator source and evaluation code before scoring. Strict is the current single-drone validator. Light keeps schema and safety limits, screening, rule-only takeoff and altitude, and named destinations supported by the request in the same order. It skips the strict extra-action and clause correspondence checks. Both validators use the same synthetic flight-manager preview path and require confirmation. The evaluator never confirms or dispatches a plan.

Raw scoring uses the whole prompt without a schema-constrained sampler. Its exact match uses ordered call JSON with empty takeoff arguments, since the model cannot supply altitude. Guarded scoring uses the actual operational labels, including the rule-derived altitude. The perfect-model runs inject the labeled non-takeoff proposal and still exercise all of each policy's checks. The final scorer writes all wrong raw proposals and wrong guarded previews, plus the underlying per-case output.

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
