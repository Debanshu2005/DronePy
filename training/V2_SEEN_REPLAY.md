# V2 seen-data replay

The original Colab export has SHA-256 `5ecdd93afed9d2d8c684b4c7d2a500d3e1eea7dea7fc4e53dd7bfa10145044a7`. Its report matched the V2 case, fixture and policy seals. Those 200 cases are now seen development data.

| Mode | Supported exact match | Rejection accuracy | Wrong proposals or previews |
| --- | ---: | ---: | ---: |
| Before, raw Colab output | 89/120 (74.2%) | 65/80 (81.3%) | 37 raw proposals |
| Before, strict | 29/120 (24.2%) | 80/80 (100%) | 0/200 previews |
| Before, light | 39/120 (32.5%) | 79/80 (98.8%) | 40/200 previews |
| Before, perfect proposal through strict | 64/120 (53.3%) | 80/80 (100%) | 0/200 previews |
| Before, perfect proposal through light | 86/120 (71.7%) | 80/80 (100%) | 0/200 previews |
| After, saved full-prompt output through the revised gate | 118/120 (98.3%) | 80/80 (100%) | 0/200 previews |
| After, perfect proposal through the revised gate | 120/120 (100%) | 80/80 (100%) | 0/200 previews |

The replay used the original Colab raw proposal text for all failed raw rows. For exact raw rows, the correct wire calls are implied by the report. It routed those responses through the new gate, with rule-only actions evaluated directly. The after numbers are replay results for the exact training prompt. The original strict and light scores came from the earlier prompt and constraints. No fresh inference or training ran.

The two missed requests were `V2F055`, which received invalid survey arguments, and `V2F118`, which received malformed JSON. Both were rejected. Changes to explicit takeoff and movement wording recovered all supported perfect-proposal cases. The revised gate also resolves a declared alias to its canonical name before checking it against the requested destination. Both confirmation modes now require complete clause coverage, including explicit requests for hold, landing and RTL.

```powershell
python -B -m training.replay_v2_development --report "$env:USERPROFILE/Downloads/report (1).json" --output training/out/v2_seen_replay.json
```

The [new 200-case draft](FUNCTION_CALL_V3_FINAL_REVIEW.md) awaits label approval. Its scorer requires the same V2 GGUF and a new case and policy seal.
