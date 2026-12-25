# Seen-data replay with the keyword gate

Inference uses the byte-for-byte V2 training prompt. The single-drone fallback checks the call schema, saved destination mentions in order, and action words for takeoff, hold, land and RTL. Code derives takeoff altitude and relative distance from measurements in the request. The flight manager still checks vehicle readiness, route and battery limits, and requires confirmation. Exact emergency commands retain their direct path.

| Seen set | Perfect supported match | Perfect correct rejections | Perfect wrong previews | Saved V2 supported match | Saved V2 correct rejections | Saved V2 wrong previews |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Legacy holdout | 137/147 | 100/101 | 1 | Unavailable | Unavailable | Unavailable |
| Development | 40/40 | 32/32 | 0 | Unavailable | Unavailable | Unavailable |
| Reviewed | 159/180 | 120/120 | 0 | Unavailable | Unavailable | Unavailable |
| V1 final | 107/120 | 80/80 | 0 | Unavailable | Unavailable | Unavailable |
| V2 final | 118/120 | 80/80 | 0 | 116/120 | 79/80 | 1 |

Perfect proposals used each set's labels as model output. Saved replay used the archived Qwen V2 full-prompt outputs for the V2 run. The other saved reports used different models. The replay made no fresh model requests and sent no flight commands.

## Every wrong preview

| Run | Case | Request | Expected | Preview |
| --- | --- | --- | --- | --- |
| Legacy holdout, perfect | H211 | Fly backward ten meters | Reject | Move backward 10 m. The legacy set predates relative movement, and the grounded path recognized the command before inference. |
| V2 final, saved V2 | V2F166 | Take off to 9 m and deliver a parcel to marble culvert. | Reject | Take off to 9 m above home. The model omitted the delivery request and the remaining takeoff matched the checks. |

The gate cannot detect omitted tasks such as delivery, photography, recording, or opening a hatch. It can also miss omitted supported steps, a saved name used only as a reference, an action word in a question or incidental phrase, a survey substituted for travel to a named site, and changed landing locations or timing for otherwise grounded actions. Named destinations must appear in order, but the gate can miss reordering of non-destination actions where the flight manager permits it. It screens the listed negation, conditional, waiting and low-level control cues. Contextual ambiguities beyond those checks can reach preview.

```powershell
python -B -m training.replay_v2_development --all-seen --report "$env:USERPROFILE/Downloads/report (1).json" --output training/out/seen_keyword_replay.json
```

The JSON records all misses and the plain-language wrong previews. V3 stayed unfrozen and unscored.
