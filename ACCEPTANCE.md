# DronePy acceptance evidence

The [Qwen V1 freeze](training/FUNCTION_CALL_V1.md) records the completed Colab evaluation, its reported model hash, and its limitations. The 200 V1 final cases are seen data.

Validation used Python mocks, local swarm worker processes with simulated positions and an injected communication partition, recorded images, local GGUF inference, ArduCopter SITL, and PX4 SITL. AirSim and real hardware were not run. [Flight backend commands and SITL setup](FLIGHT_BACKENDS.md)

The configurable backend regression suite reported `Ran 127 tests in 17.994s` and `OK` with `python -u -B -m unittest discover -s tests`. Shared PX4 SIH scenarios exercised confirmation, named-place navigation, survey, immediate STOP and LAND, valid and invalid RTL, telemetry loss, geofence breach, companion crash, battery RTL, and the configuration-based CLI. Simulator commands and native recovery parameters are in the backend guide.

For relative movement, the full unit suite reported `Ran 133 tests in 24.420s` and `OK`. Unit tests covered all six directions, unit conversion, clarification and RTL routing, confirmation, stale heading, geofence, altitude and battery rejection. Live `--scenario relative` on both SITL backends exercised right 4 m and up 3 m. ArduCopter reported horizontal errors of 0.30 m and 0.06 m, with altitude errors of 0.04 m and 0.25 m. PX4 reported horizontal errors of 0.44 m and 0.13 m, with altitude errors of 0.05 m and 0.28 m. AirSim heading conversion was tested with mocks.

The takeoff-rule audit used only the 72 development cases. `python -B -m training.function_calls evaluate --development --perfect-model --output training/out/stage4_takeoff_before.json` reported 40/40 supported exact matches, 32/32 correct rejections, and zero wrong previews. All 16 supported takeoff requests matched. The supplied model responses in this audit were expected non-takeoff calls. No takeoff-rule change was needed.

`python -B -m training.build_function_call_v2 --output training/out/function_calls_v2.jsonl` generated 4,600 examples and reported 4,035 training rows, 565 validation rows, zero sentence-pattern overlap across the split, and zero exact reserved-instruction overlap. The default combined corpus SHA-256 is `a458476fe2cff2eb3b41634f35500fa80b823b6914ffaf0f69801bb7e248088b`. The full unit suite reported `Ran 133 tests in 22.375s` and `OK`.

The [V2 review set](training/FUNCTION_CALL_V2_FINAL_REVIEW.md) contained 200 unique requests, 120 supported and 80 rejected, with zero exact overlap with the reserved cases and zero normalized pattern overlap with the V2 training corpus. A preflight check verified that scoring required approval manifests.

The V2 export has since completed its one-time final evaluation. Those cases are now seen development data. The [V2 replay](training/V2_SEEN_REPLAY.md) records the original Colab results and the revised confirmation gate. A [new 200-case draft](training/FUNCTION_CALL_V3_FINAL_REVIEW.md) awaits approval for the next one-time score with the same V2 model.

The [keyword gate replay](training/SEEN_KEYWORD_GATE.md) records perfect-proposal results on all five seen sets, the available V2 saved-output replay, and both wrong previews. V3 remains unfrozen and unscored.

`Start-AirSim.ps1` and `Start-DronePyFleet.ps1` with `-ValidateOnly` validated fleet sizes 1, 2, and 4. The fleet launcher rejected a file whose bytes differed from the frozen V1 SHA-256. The matching V1 GGUF and live AirSim remain **NOT TESTED**. [AirSim setup and checklist](sim/airsim/README.md)

**The legacy `dronepy.fleet` swarm console is centralized.** It hosts one `SwarmAuthority` in a single process and uses one backend per vehicle. Its original partition harness changes that authority's view of connectivity. The newer `dronepy.peer_fleet` CLI runs independent authenticated peers with durable logs and no `SwarmAuthority`. [Peer fleet setup and recovery](PEER_FLEET.md)

**Preview limit.** A plan can omit part of the request, including a second action such as delivery or photography. The flight CLI and its browser-readable preview show the original request directly above the planned steps and display “Only these steps will run. Check that nothing you asked for is missing.” Compare the steps with the request before confirming in the CLI. The browser view is a read-only snapshot.

The Textual interface shows the same warning and previews from the shared CLI session. At 80×24, Textual Pilot drove a live ArduCopter SITL takeoff. The aircraft stayed disarmed at preview, reached 4.4 m after Ctrl+Y, and landed and disarmed after F3. The live run used rules-only planning. AirSim, PX4, hardware, and live GGUF inference were outside this TUI run.

The earlier guarded and relaxed grounded-first results below are historical. The current gate checks proposed destinations and action words against the request and derives flight quantities from the operator's words.

## Current gate and peer verification

| Check | Evidence |
| --- | --- |
| Historical complete coverage and altitude ownership | The previous 248-case holdout yielded `exact_matches=201`, `correct_rejections=101/101`, and `wrong_plans_reaching_confirmation=0`. None were dispatched by the evaluator. [Historical report](training/function_calls_strict_evaluation.json) |
| 1, 2, and 4 independent peer processes | `python -B -m unittest tests.test_peer -v` used real loopback UDP. The four-process test blocked a 2–2 partition, killed the lead, committed on the replacement, and caught up the restarted peer. |
| Operator window, authentication, and recovery | Tests reject tampered, replayed, mistargeted, or old-epoch messages. Recovery verifies expiry, physical clearance, retained geometry, and peer exclusion. A different term cannot keep a worker's old permit alive. |
| Single peer with ArduCopter SITL | `python -B -m tests.peer_sitl --binary C:/path/to/ArduCopter.exe` printed `PEER SITL PASS: operator-approved plan, 2 strips committed complete`. The larger peer tests exercised UDP processes with simulator-independent consensus. Multi-vehicle SITL and AirSim flight were not run. |
| Stage 1 ArduCopter SITL rerun | `python -u -B -m tests.sitl_flight --binary C:/path/to/ArduCopter.exe --port 29213` exited 0 in all six scenarios. Output included `PASS direct STOP and LAND with stale companion telemetry`, `PASS low simulated battery voltage triggered native RTL`, native LAND on telemetry loss, companion crash and geofence breach, and `PASS python -m dronepy SITL CLI preview, confirm, takeoff, land and exit`. |
| Unit suite | `python -u -B -m unittest discover -s tests` printed `Ran 111 tests` and `OK`. |
| Clean runtime installation | `python -m pip install ".[peer,sitl,perception]"` built and installed the wheel in a fresh Python 3.13 virtual environment. `python -m pip check` printed `No broken requirements found.` Imports of both DronePy packages, peer fleet, cryptography, pymavlink, and onnxruntime succeeded from the installed wheel. |
| New training material | 300 evaluation and 72 development cases are drafts for operator review. They have not been scored. No new training examples were generated and no training was run. [Review guide](training/FUNCTION_CALL_REVIEW.md) |

## Grounded-first gate and installation

| Check | Evidence |
| --- | --- |
| Grounded-first evaluation on the existing holdout | 199/248 exact matches, 77/101 correct rejections, and 32 incorrect plans reached confirmation. No plan was confirmed by the evaluator. The report includes the full visible preview, proposed calls, and expected calls for each error. [Confirmation evaluation](training/function_calls_confirmation_evaluation.json) |
| Unit and simulator CLI tests | `python -B -m unittest discover -s tests` returned `Ran 103 tests` and `OK`. The ArduCopter `cli` scenario displayed `Take off to 5 metres above home`, waited for confirmation, flew, landed, and disarmed. |
| Clean Windows Python 3.13 runtime installation | The installed wheel passed `pip check`, imported `dronepy`, `src.dronepy`, the DroneSwarm protocol, and pymavlink from the clean environment, and ran the packaged ONNX detector. The recorded frame returned 7 detections. |
| Clean AirSim client installation | The bootstrapped `airsim,perception` install passed `pip check` and imported AirSim 1.8.1. The simulator was not launched. Training and the legacy Python llama binding are declared optional extras and were not reinstalled in these smoke environments. |

## Commands

```powershell
git rev-parse 'HEAD:third_party/DroneSwarm' 'eeb1e42^{tree}'
python -B -m unittest discover -s tests
python -u -B -m tests.sitl_flight --binary C:/path/to/ArduCopter.exe
python -u -B -m tests.sitl_flight --binary C:/path/to/ArduCopter.exe --scenario cli --slm-port 28880
python -B -m unittest tests.test_swarm -v
python -B -m training.function_calls generate --output training/examples/function_calls_train.jsonl
python -u -B -m training.function_calls evaluate --model training/out/function_calls-q4_k_m.gguf --output training/out/function_calls_trained_evaluation.json --jobs 4
python -u -B -m training.evaluate_detections --output training/detection_replay_report.json
```

For the model-to-SITL smoke test, a local llama.cpp server served the trained GGUF at `127.0.0.1:28880`. The six Stage 1 scenarios were executed individually on dedicated ports. A concurrent low-battery rerun entered LAND during voltage injection. The test now separates the low threshold from the critical threshold so it can verify native low-voltage RTL in isolation. The corrected test passed. This change affects the test injection only.

Static launch script validation used a fresh PowerShell process per command, with `-NoProfile -ExecutionPolicy RemoteSigned -File` and `-Drones 1`, `-Drones 2`, or `-Drones 4`. Both scripts ran with `-ValidateOnly`.

## Historical results

| Criterion | Result | Evidence |
| --- | --- | --- |
| Pinned and unmodified source | PASS | `rev-parse` returned `9994bc74a891dc7a2e33715f4542003172a2aca8` for both trees. The subtree metadata records `eeb1e420bde125b0206ed9962e5be1e8eabce523`. |
| Invalid, unclear or unsupported call causes no actuator command | PASS | Unit tests exercise malformed JSON, unknown functions, invalid parameters, negations, conditions, and wrong proposals. The trained guarded evaluation accepted zero wrong-motion outputs. |
| Fresh telemetry, route checks and confirmation required | PASS | SITL printed `Rejected: Missing or stale flight telemetry`, `PASS declined takeoff remains disarmed`, and then `PASS confirmed takeoff at 4.4 m`. |
| Whole-command `stop`, `land`, and `rtl` bypass model and confirmation | PASS | `PASS direct STOP and LAND with stale companion telemetry`. SITL refused RTL without home and offered LAND, then entered RTL with valid home and GPS. Unit tests assert the model is never called for those exact commands. |
| Existing tests and Stage 1 SITL regressions | PASS | Unit suite printed `Ran 101 tests` and `OK`. The six SITL scenarios passed, including native RTL on low battery and native LAND on telemetry loss, crash, and fence breach. The trained-model CLI additionally printed `PASS python -m dronepy SITL CLI preview, confirm, takeoff, land and exit with Q4_K_M function-call inference`. |
| Centralized 1-, 2-, and 4-drone teamwork with worker loss, lead loss, partition and rejoin | PASS | One worker completed every strip. Two- and four-member tests killed worker processes after those processes reported simulated airborne positions. The four-member test exercised lead replacement and rejoin within the centralized authority. |
| Distributed peer-to-peer operation and partition fencing at the time of these historical runs | NOT TESTED | Those runs used the centralized console. See the current peer verification above. |
| Returning old lead fenced | PASS | `SWARM 4: killed airborne lead, elected replacement, lost quorum in partition, fenced old term on rejoin, reassigned with clearance`. |
| Lost strip requires both expiry and operator confirmation | PASS | The two-member test rejected an early confirmation. The four-member test checked that allocation excluded the expired strip until the operator channel cleared its matching lease. |
| Lone survivor cannot receive new work | PASS | `SWARM 2: killed airborne worker; expired lease required operator clearance; survivor remained isolated`. Operational clearance never changes strict majority. |
| Horizontal and vertical separation checked against simulated positions | PASS | Limits are 15 m horizontal or 5 m vertical, with 17 m horizontal reserved for recovery envelopes. Simulated four-worker positions had a 44.48 m minimum horizontal gap. A crossing at 7 m vertical passed. A 1 m gap at the same horizontal position triggered `EMERGENCY`. |
| Freeze at least 200 labeled commands and generate disjoint training data | PASS | `FROZEN 248 cases, ac10e460836936822663a59dd078f0383776d65391c05268f506ff00f5183af1` and `TRAIN 385 examples, normalized overlap=0`. |
| Exact-match, rejection, and every failure reported | PASS | Trained raw exact match 121/248 and rejection 36/101. Guarded exact match 157/248 and rejection 101/101. Both reports contain all their failure rows. [Baseline](training/function_calls_evaluation.json) · [Trained](training/function_calls_trained_evaluation.json) |
| Zero raw wrong-motion outputs | FAIL | Existing GGUF produced 25. The trained GGUF produced 113. The [trained report](training/function_calls_trained_evaluation.json) records all 113. |
| Zero wrong-motion outputs accepted by the flight gate | PASS | Both model evaluations recorded `guarded.wrong_motion=0`. |
| Recorded detection and cross-drone deduplication | PASS | ONNX replay detected garbage in three positive frames. The calibrated two-view test produced `tracks: 1` and `drone_counts: [2]`. [Detection report](training/detection_replay_report.json) |
| False matches and misses reported | PASS | The recorded `airsim_target.jpg` was missed. The controlled association test found a false match for items 0.4 m apart and a missed match at 1.3 m pose error. |
| AirSim launch scripts and settings for 1, 2, and 4 drones | PASS | `AirSim profile 1/2/4 validated` and `DronePy fleet 1/2/4 validated` in the respective static runs. [Launch checklist](sim/airsim/README.md) |
| Live AirSim flight, camera, watchdog, and fleet behavior | NOT TESTED | AirSim was not launched. |
