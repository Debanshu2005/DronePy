# Example Datasets

`planner_examples.jsonl` is a starter supervised dataset for DronePy's planner.

It deliberately mixes:

- normal missions
- degraded-mode fallbacks
- emergency overrides
- different sensor combinations
- different FC families

Use it as a seed set, not a final production dataset.

Additional grouped datasets:

- `normal_missions.jsonl`
- `degraded_cases.jsonl`
- `emergency_cases.jsonl`

Together, the grouped sets contain more than 50 examples and are better suited
for a first meaningful fine-tuning run than the tiny starter file alone.

Good next additions:

- more partial-failure examples
- more no-GPS scenarios
- more mission-resume examples
- payload-specific missions for your real drone hardware
- logs converted from SITL or real flights
## V2 function-call corpus

`python -B -m training.build_function_call_v2 --output training/out/function_calls_v2.jsonl` combines the 4,000 V1 synthetic rows with 600 new rows. The additions cover all relative directions, distance units, cue and condition refusals, vague destinations, unsupported actions, saved aliases, and action ordering. The fixed seed is 4519.

Add independently authored examples to `function_calls_human.jsonl`, one JSON object per line with `instruction`, `places`, `areas`, and `response`. An optional `aliases` object maps each alias to a listed canonical name under `places` or `areas`. Use `{"calls":[]}` for an unsupported request. Keep measured takeoff values in the instruction and leave takeoff arguments empty. A movement label has `direction` and `distance_m`; the flight rules independently extract both from the operator's wording and use those values for flight.

With the human file empty, the audit reported 4,600 rows, with 4,035 training and 565 checkpoint-validation rows. The normalized sentence patterns were disjoint (339 training, 42 validation). The normalized commands had zero exact overlap with the reserved review, development, holdout and V1 final cases. Drafts matching `training/function_call_final*_draft.jsonl` are also reserved when they exist.

