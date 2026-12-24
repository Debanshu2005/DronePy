# DronePy AirSim setup and test checklist

The supplied settings target a local SimpleFlight environment with a flat survey scene. Each launch position is at least 65 m from the others and every vehicle has a downward-facing `bottom_center` camera. Use `settings-1.json`, `settings-2.json`, or `settings-4.json`. The script passes AirSim an explicit settings path. It does not replace `Documents/AirSim/settings.json`. [AirSim settings](https://microsoft.github.io/AirSim/settings/) · [AirSim cameras](https://microsoft.github.io/AirSim/image_apis/)

## Launch when ready to run AirSim

Install the AirSim client with `python -m pip install -e ".[airsim]"`. Add the `perception` extra for shared detections. Run from the DronePy checkout so the vendored models and code are available.

In one PowerShell terminal, select the fleet size and start your simulator executable.

```powershell
.\sim\airsim\Start-AirSim.ps1 -Drones 4 -AirSimExe 'C:\AirSim\Blocks.exe'
```

In another terminal, use the same fleet size and your Colab V1 GGUF to start DronePy. The launcher checks the SHA-256 against the V1 report, starts the supplied llama.cpp server on loopback, and closes that server when the fleet console exits. Model logs are under `logs/airsim`. [Frozen Qwen V1 identity](../../training/FUNCTION_CALL_V1.md)

```powershell
.\sim\airsim\Start-DronePyFleet.ps1 -Drones 4 -Area 'practice field' -Detect `
  -FrozenModel 'C:\Models\qwen3-06b-dronepy-Q4_K_M.gguf' -LlamaServer 'C:\llama.cpp\llama-server.exe'
```

Enter `Begin the practice field survey` to exercise the model-backed path, or `survey practice field` to use the built-in grammar. The fleet console accepts only a survey of the configured area from the planner. Enter `confirm NUMBER` to execute a numbered preview, `status` to inspect strip state, or `detections` for shared observations. Whole-command `stop`, `land`, and `rtl` use the immediate route.

The fleet launcher owns one local authority and named simulator adapters. The authority stores the approved plan and term separately from the current lead. The formation geometry and collision evaluator come from the pinned DroneSwarm subtree. Each lease reserves entry, scan, landing, and a conservative horizontal envelope that contains emergency return paths. The simulator separation limits are 15 m horizontally and 5 m vertically. The allocator requires at least 17 m horizontally between recovery envelopes to allow for endpoint tolerance. The watchdog runs separately for each AirSim vehicle and requests LAND if its controller process exits or stops sending pulses.

## Checks to run

- [ ] Validate both scripts with `-ValidateOnly` for 1, 2, and 4 drones. Supply `-FrozenModel` to verify the V1 bytes without starting the model server or AirSim.
- [ ] Check that startup shows the selected named vehicles disarmed, at the configured launch positions, with fresh position, GPS, and home telemetry.
- [ ] Try an unsupported command. Check that the console rejects it without sending a flight command. Preview a survey and check that the vehicles stay on the ground until the corresponding lease is confirmed.
- [ ] Verify that one drone can finish every strip. With 2 and 4 drones, log simulated positions throughout ingress, survey, landing, and recovery. Check the 15 m horizontal and 5 m vertical limits against the telemetry.
- [ ] Interrupt an active worker in the swarm test harness. Check that the strip becomes `UNRESOLVED` after lease expiry and that unaffected strips can continue where their reservations allow. At the console, use `clear STRIP LEASE landed` or `clear STRIP LEASE left_area` only after operator verification of that aircraft.
- [ ] Partition the workers in the swarm test harness. Check that the majority can elect a replacement lead and that the previous lead's term cannot issue new assignments on rejoin. A lone survivor of two stays isolated.
- [ ] Test `stop`, `land`, and `rtl` directly. Break telemetry during a flight and check that the separate AirSim watchdog attempts LAND. Kill a controller process and confirm touchdown independently in the scene.
- [ ] Verify the camera is nadir and the ground is flat before using projected positions. Present a known item to two vehicles, compare its ground association with the scene, and record both missed and false matches. The replay suite also runs without AirSim.

```powershell
python -B -m unittest discover -s tests
python -B -m training.evaluate_detections --output training/out/detection_replay_report.json
```

Static validation ran for all three fleets. Each profile reported `AirSim profile N validated` and `DronePy fleet N validated`. The launcher rejected a nonmatching file. The Colab V1 GGUF was unavailable locally. The matching-artifact launch and all live AirSim results remain **NOT TESTED**.
