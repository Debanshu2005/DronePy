# DronePy

DronePy is a starter codebase for a lightweight onboard drone runtime that:

- detects connected devices
- probes the attached flight controller
- builds a normalized capability profile
- feeds those features into a learned planner
- executes approved actions behind a safety boundary

The project intentionally keeps mission planning model-facing. The deterministic
parts are limited to hardware/protocol discovery, capability observation, and
safety overrides.

## Architecture

`device_inventory`

- hardware discovery providers
- normalized `DetectedDevice` records

`fc_probe`

- protocol-aware flight-controller probing
- controller family identification
- capability evidence extraction

`profile_store`

- persists controller snapshots and action outcomes
- lets the system accumulate observed capabilities over time

`planner`

- learned-planner interface
- structured feature payload for local or external models

`planner.encoder`

- converts natural-language instructions into dense vectors
- pluggable backends: `hashing` (offline deterministic), `llama_cpp` / `embedding_gemma` (GGUF model via llama-cpp-python)
- `FallbackPromptEncoder` auto-degrades to hashing if the model fails

`planner.retriever`

- indexes training mission templates by their instruction embeddings
- at inference time, finds the most similar templates (cosine similarity)
- injects compact "Retrieved Mission Context" into the planner prompt

`executor`

- action execution registry
- dry-run friendly by default

`safety`

- hard-stop guardrails for battery, link health, and missing capabilities

`runtime`

- end-to-end orchestration pipeline

## Encoder → Retriever Pipeline

The planner now follows this inference path:

```
user prompt
  → encoder (HashingPromptEncoder or LlamaCppPromptEncoder)
  → prompt embedding/vector
  → MissionTemplateRetriever (cosine similarity over training examples)
  → planner prompt (with "Retrieved Mission Context" section)
  → SLM decoder (llama_cpp or llama_cli)
  → structured mission JSON
  → SafetyGuard
  → flight controller
```

### Configuration

Inside `config.json` → `planner.encoder`:

| Key              | Default   | Description                                         |
|------------------|-----------|-----------------------------------------------------|
| `enabled`        | `true`    | Set `false` to skip encoding entirely               |
| `backend`        | `"auto"`  | `"hashing"`, `"llama_cpp"`, `"embedding_gemma"`, `"auto"` |
| `model_path`     | `""`      | Path to a GGUF embedding model (e.g. EmbeddingGemma) |
| `dimension`      | `128`     | Vector dimension for the hashing fallback            |
| `top_k`          | `2`       | Number of similar templates to retrieve              |
| `min_score`      | `0.15`    | Minimum cosine similarity to include a template      |
| `template_paths` | `[]`      | JSONL files containing training mission examples     |

When `backend` is `"auto"`, the encoder tries to load the GGUF model at
`model_path`; if the file is missing or `llama-cpp-python` is not installed, it
silently falls back to the deterministic hashing backend. This means the repo
works offline with no model download required.

## Quick Start

Install the simulator and recorded-image dependencies from the checkout.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[peer,sitl,perception]"
.\.venv\Scripts\python.exe -m pip check
```

The base package includes the protocol dependency. Optional extras in `pyproject.toml` declare simulation, perception, the legacy `llama-cpp-python` binding, and LoRA training dependencies. The function-call planner connects to a separately installed `llama-server`. Quantized LoRA also uses the `quantized-training` extra and a compatible CUDA installation. ArduCopter SITL, AirSim, and the llama.cpp server and quantizer are external executables. Use the checkout for simulator profiles, test recordings, and training scripts.

The `airsim` extra targets the legacy 1.8.1 Python client. Its source package imports dependencies during setup. In a dedicated environment, install `setuptools`, `wheel`, `numpy`, `opencv-contrib-python`, and `msgpack-rpc-python` first. On Python 3.12 or later, also install `backports.ssl-match-hostname` before running `pip install --no-build-isolation ".[airsim,perception]"`. Live AirSim behavior requires a separate simulator test. [AirSim client setup](https://microsoft.github.io/AirSim/apis/)

For one independent process per drone, use `python -m dronepy.peer_fleet` with the `peer` extra and a signed mission epoch. [Peer fleet setup and recovery](PEER_FLEET.md)

```bash
python -m dronepy "track a target and stream video"
```

The default CLI uses a null planner, so it performs discovery and safety
preparation but will not generate a mission until you inject a planner model.

## Training

The repo now includes a `training/` folder with:

- planner dataset schema
- example JSONL mission data
- planner evaluation prompts and evaluator
- LoRA fine-tuning script
- LoRA merge script
- GGUF export instructions aligned to DronePy's planner prompt format

Start with [training/README.md](D:/CityGrid/my-project/DronePy/training/README.md).

### Evaluate A Trained Planner

Run the curated evaluator against the active model:

```bash
python training/evaluate_planner.py --config config.json --cases training/eval_prompts.jsonl
```

This is useful before deploying a new model to the drone or Raspberry Pi.

### Raspberry Pi Deployment

Use [config.pi.example.json](D:/CityGrid/my-project/DronePy/config.pi.example.json) as a starting config and follow
[training/PI_DEPLOYMENT.md](D:/CityGrid/my-project/DronePy/training/PI_DEPLOYMENT.md) for the Pi runtime path.

## Next Steps

1. Plug in a real learned planner that emits `MissionPlan`.
2. Add MAVLink/DroneCAN adapters with live protocol probing.
3. Feed execution outcomes back into `ProfileStore` for capability learning.
4. Add platform-specific providers for Raspberry Pi GPIO, CSI cameras, and I2C.
