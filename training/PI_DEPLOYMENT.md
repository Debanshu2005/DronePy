## Raspberry Pi Deployment

This guide assumes:

- Raspberry Pi 4B
- Raspberry Pi OS 64-bit
- local `GGUF` model already produced
- `llama.cpp` installed on the Pi with `llama-cli` available on `PATH`
- flight controller connected over UART or USB

### 1. Copy the project

Copy the repository onto the Pi.

Recommended files to keep on the Pi:

- `dronepy/`
- `training/eval_prompts.jsonl`
- `config.pi.example.json`
- `models/drone_slm-q4_k_m-v2.gguf`

Do not copy large temporary artifacts such as:

- `training/out/tinydrone_merged_v2/`
- old checkpoints under `training/out/`
- temporary `f16` GGUF exports

### 2. Create a Pi runtime environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install pymavlink
```

If you plan to use `llama-cpp-python` on the Pi instead of `llama-cli`, install it separately and switch the planner backend. The current recommended path is `llama-cli`.

### 3. Install `llama.cpp`

Make sure the following command works on the Pi:

```bash
llama-cli -h
```

If it does not, install or build `llama.cpp` and place `llama-cli` on `PATH`.

### 4. Prepare config

Copy:

- `config.pi.example.json` -> `config.json`

Then adjust:

- `hardware.flight_controller.port`
- `hardware.flight_controller.baud`
- sensor paths and buses
- any mission behavior values specific to your aircraft

### 5. Verify the planner first

Run planner-only mode before testing the FC:

```bash
python -m dronepy --config config.json --planner-only "monitor the crops"
```

Expected result:

- valid JSON plan
- no fallback abort due to planner failure

### 6. Evaluate the model on the Pi

Run the curated evaluation set:

```bash
python training/evaluate_planner.py --config config.json --cases training/eval_prompts.jsonl --output logs/planner_eval_v2.json
```

Review:

- task selection
- action ordering
- warnings
- invalid device/action combinations

### 7. Test full dry-run with FC attached

```bash
python -m dronepy --config config.json --dry-run "monitor the crops"
```

Expected result:

- planner output
- safety output
- no `flight controller not reachable` warning if wiring and MAVLink are correct

### 8. Test actual mission supervision

Use a simple low-risk instruction first:

```bash
python -m dronepy --config config.json "monitor the crops"
```

Start with:

- bench power or safe test setup
- props removed for initial FC command validation
- low-altitude controlled outdoor testing only after command verification

### 9. Pi tuning notes

For the Pi 4B:

- keep `Q4_K_M` as the first deployment target
- use `max_tokens` around `256-300` unless you need more
- keep prompts short and plans capped to a few steps
- prefer `llama-cli` over heavier Python inference stacks when stability matters

### 10. Cleanup after deployment

Keep:

- final GGUF in `models/`
- active `config.json`
- logs you actually want

Remove:

- old GGUF variants you no longer compare
- temporary exports
- unused checkpoints
