"""Shared prompt builder for DronePy planner training and inference."""

from __future__ import annotations

from typing import Any


def build_planner_prompt(
    instruction: str,
    controller_family: str,
    armed: bool,
    battery_voltage: float | None,
    sensors: list[dict[str, Any]],
    behavior: dict[str, Any],
    recent_missions: list[dict[str, Any]],
    retrieved_templates: list[dict[str, Any]] | None = None,
) -> str:
    """Build the exact prompt format expected by the DronePy planner."""
    device_list = ", ".join(f"{sensor['name']}({sensor['type']})" for sensor in sensors)

    past_context = ""
    for mission in recent_missions:
        past_context += (
            f"- {mission['task_type']}: {mission['outcome']} "
            f"(battery {mission['battery_start_v']}V->{mission['battery_end_v']}V)\n"
        )

    retrieval_context = ""
    for template in retrieved_templates or []:
        steps = ", ".join(
            f"{step.get('action', '')}/{step.get('device', '')}"
            for step in template.get("steps", [])
        )
        retrieval_context += (
            f"- Similar instruction: {template.get('instruction', '')}\n"
            f"  Task: {template.get('task', 'UNKNOWN')} | Steps: {steps}\n"
        )

    retrieval_section = ""
    if retrieval_context:
        retrieval_section = f"""
### Retrieved Mission Context:
{retrieval_context}"""

    return f"""### Instruction:
{instruction}

### Hardware:
FC: {controller_family} | Armed: {armed}
Sensors: {device_list}
Battery: {battery_voltage}V

### Behavior Rules:
Default altitude: {behavior['default_altitude_m']}m
RTL on low battery: {behavior['rtl_on_low_battery']}
Battery cutoff: {behavior['battery_cutoff_voltage']}V
Max duration: {behavior['max_mission_duration_min']}min

### Recent Mission History:
{past_context or 'No previous missions.'}
{retrieval_section}

### Response:
Return valid JSON only.
Use a short plan with at most 5 steps.
Prefer high-level actions only.
Use lowercase device names like fc, camera, thermal, gps, lora, imu.
Set warning to null unless there is a real operational warning.
For battery emergencies, return rtl only.
For missing required payloads or unreachable controllers, return abort only.
Do not explain the plan outside the JSON object."""
