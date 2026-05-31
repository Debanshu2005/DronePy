## Real-World Planner Dataset V2

This dataset is a larger curated JSONL set for DronePy mission-planner fine-tuning.

Primary training file:

- `training/examples/full_planner_dataset_v2.jsonl`

Coverage focus:

- Real FC families seen in the field: `PX4` and `ArduPilot/APM`
- Real controller boards in metadata: `Pixhawk 4`, `Pixhawk 4 Mini`, `Pixhawk 6C`, `Pixhawk 6X`, `Cube Orange`, `Cube Orange+`, `Durandal`
- Mission types:
  - crop survey
  - thermal crop scan
  - orchard and vineyard inspection
  - terrain and construction mapping
  - dam, levee, canal, berm, shoreline, and embankment inspection
  - bridge, tower, turbine, powerline, road, rail, harbor, and roof inspection
  - perimeter and shoreline patrol
  - SAR and thermal rescue search
  - fire hotspot scan
  - wildlife count and anti-poaching patrol
- Degraded cases:
  - missing thermal
  - missing camera
  - missing GPS
  - no long-range link
  - low battery margin
  - already-armed aircraft
  - unknown FC family
  - repeated partial or failed missions
- Emergency cases:
  - battery below cutoff
  - critical battery in flight
  - FC unreachable
  - probe timeout
  - missing navigation health
  - no usable detection payload

Important limitation:

- This is still a curated synthetic dataset, not a flight-log dataset.
- It is designed to be operationally plausible and closer to real field conditions, but it is not a substitute for SITL logs, HIL logs, or real mission telemetry.

Recommended training command:

```powershell
python -X utf8 training/finetune_lora.py --dataset training/examples/full_planner_dataset_v2.jsonl --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --output-dir training/out/tinydrone_lora_v2 --batch-size 1 --grad-accum 16 --max-seq-length 512 --gradient-checkpointing --load-in-8bit
```

Recommended next data sources for `v3`:

- PX4 SITL mission logs
- ArduPilot SITL mission logs
- Real FC probe snapshots from your hardware
- Real mission history from `MissionLog`
