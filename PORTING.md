# DroneSwarm port

The source is `Debanshu2005/DroneSwarm`, branch `garbage-detection`, commit `eeb1e420bde125b0206ed9962e5be1e8eabce523`. Stage 1 adapts selected logic from the files below. No source file was copied wholesale. Imports in the port use `dronepy`.

The upstream tree is now checked in verbatim under `third_party/DroneSwarm` via Git subtree. DronePy wrappers load that tree on demand and retain upstream's internal module names. The vendored tree is read-only for this project.

| Source at that commit | DronePy destination | Adapted behavior |
| --- | --- | --- |
| `DroneOS/core/command_handler.py` | `dronepy/flight/command_handler.py`, `dronepy/flight/flight_manager.py` | Registered command dispatch, operator interruption, and the safety gate. Missing and stale telemetry fail the planned-flight gate. |
| `DroneOS/core/flight_manager.py` | `dronepy/flight/flight_manager.py` | Altitude validation, takeoff, position hold, landing and RTL, and clearing active navigation on interruption. |
| `DroneOS/adapters/px4_adapter.py` | `dronepy/flight/arducopter.py` | Field-level telemetry validity, ArduCopter GUIDED takeoff, position targets in a defined altitude frame, and terminal modes. Transport uses pymavlink. |
| `DroneOS/core/interfaces.py`, `DroneOS/core/intents.py`, `DroneOS/core/flight_state.py`, `DroneOS/shared/protocol/messages.py` | `dronepy/flight/flight_manager.py` | Minimal controller operations, flight step and state records, and telemetry fields needed by Stage 1. |

## Stage 1 simulation

Use the pymavlink dependency in `requirements.txt`. Start ArduCopter SITL with `tests/arducopter_stage1.parm` and the example home at `-35.363261,149.165230,584,0`. Set its TCP port to match `--sitl-port`.

```powershell
python -m dronepy --sitl-port 25763 --places places.sitl.example.json
```

The Stage 1 CLI owns a single `tcp:127.0.0.1:PORT` connection and does not start the existing DronePy MAVLink probe. It checks for an ArduCopter heartbeat and the simulator-only `SIM_SPEEDUP` parameter before sending flight commands. Use an isolated simulator endpoint directly, with no hardware bridge or second GCS heartbeat source for system ID 255. The regular DronePy CLI remains available without `--sitl-port`.

Enter `takeoff`, `takeoff to 5 m`, `go to east marker`, `survey practice field`, or `hold`. Type `confirm` or `decline` after a preview. The plan uses the launch location as the expected home for a new takeoff and verifies it again after arming. The example battery model uses a fixed takeoff and landing allowance, a per-meter allowance, and a reserve. The survey uses a back-and-forth flight pattern over a saved rectangle. Exact `stop`, `land`, and `rtl` bypass the planner and confirmation. `stop` requests BRAKE. When RTL is unavailable, the CLI gives the reason and offers `land` without issuing it automatically.

## Flight recovery

| Trigger | Companion response | ArduCopter parameters and behavior |
| --- | --- | --- |
| Battery approaches return reserve | Cancel remaining flight steps. Request RTL if the navigation state supports it and battery remains above the landing reserve. Otherwise request LAND. | Independent voltage fallback uses an active battery monitor (`BATT_MONITOR=4` in this fixture), `BATT_LOW_VOLT=11`, `BATT_CRT_VOLT=10.5`, `BATT_LOW_TIMER=2`, `BATT_FS_LOW_ACT=2` for RTL and `BATT_FS_CRT_ACT=1` for LAND. The fixture sets `BATT_CAPACITY=5000` and simulates a 5 Ah battery. |
| A required telemetry stream goes stale | Cancel the route and withdraw GCS heartbeats. Recovered telemetry does not resume the route. | Native LAND after `FS_GCS_TIMEOUT=3`, with `FS_GCS_ENABLE=5`, `FS_OPTIONS=0` and GCS system ID `255` (`MAV_GCS_SYSID`, or `SYSID_MYGCS` on older firmware). If a high end of the GCS ID range is configurable, leave it disabled or set it to `255`. |
| Companion process exits or crashes | The process can no longer send commands or heartbeats. | The same GCS LAND failsafe operates on the flight controller. |
| Geofence breach | Cancel remaining flight steps and request LAND at the inner companion boundary. When the FC already reports a breach, defer to its native LAND. | `FENCE_ENABLE=1`, `FENCE_TYPE=3`, `FENCE_ACTION=2`, `FENCE_RADIUS=65`, `FENCE_ALT_MAX=20`, `FENCE_MARGIN=2`, and home-relative maximum altitude. The companion uses 45 m and 15 m respectively. |

For RTL the fixture sets a 5 m home-relative return altitude, zero additional climb, and final altitude zero for landing. The equivalent older firmware values are `RTL_ALT=500`, `RTL_CLIMB_MIN=0`, and `RTL_ALT_FINAL=0` in centimeters. See the ArduPilot [GCS failsafe](https://ardupilot.org/copter/docs/gcs-failsafe.html), [battery failsafe](https://ardupilot.org/copter/docs/failsafe-battery.html), and [fence](https://ardupilot.org/copter/docs/common-geofencing-landing-page.html) documentation.

```powershell
python -B -m unittest discover -s tests
python -u -B -m tests.sitl_flight --binary C:/path/to/ArduCopter.exe
```
