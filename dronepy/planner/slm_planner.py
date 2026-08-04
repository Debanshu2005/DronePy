"""Offline small-language-model planner for structured mission procedures."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..capability_profile import CapabilityProfile
from .encoder import PromptEmbedding, create_prompt_encoder
from .prompt_builder import build_planner_prompt
from .retriever import MissionTemplateRetriever, RetrievedMissionTemplate

try:
    from llama_cpp import Llama
except ImportError:  # pragma: no cover - exercised via fallback tests
    Llama = None


def build_prompt(
    instruction: str,
    profile: CapabilityProfile,
    recent_missions: list[dict[str, Any]],
    behavior: dict[str, Any],
    retrieved_templates: list[dict[str, Any]] | None = None,
) -> str:
    """Build the planner prompt from instruction, hardware, and mission history."""
    return build_planner_prompt(
        instruction=instruction,
        controller_family=profile.fc.controller_family,
        armed=profile.fc.armed,
        battery_voltage=profile.fc.battery_voltage,
        sensors=profile.all_sensors(),
        behavior=behavior,
        recent_missions=recent_missions,
        retrieved_templates=retrieved_templates,
    )


class SLMPlanner:
    """Use a local GGUF model to create structured offline mission procedures."""

    TASK_ENUM = [
        "ABORT",
        "ANTI_POACHING_PATROL",
        "BEACH_LITTER_SURVEY",
        "BERM_INSPECTION",
        "BRIDGE_INSPECTION",
        "CANAL_INSPECTION",
        "CANOPY_HEALTH_MAP",
        "CANOPY_INSPECTION",
        "CONSERVATIVE_INSPECTION",
        "CONSERVATIVE_THERMAL_SEARCH",
        "COASTAL_EROSION_SURVEY",
        "COOLING_TOWER_INSPECTION",
        "CROP_SURVEY",
        "DAM_INSPECTION",
        "DEBRIS_SURVEY",
        "EMERGENCY_RTL",
        "EROSION_SURVEY",
        "FENCE_PATROL",
        "FIRE_HOTSPOT_SCAN",
        "FLOOD_DAMAGE_MAP",
        "GREENHOUSE_INSPECTION",
        "HARBOR_INSPECTION",
        "HEAT_LOSS_SCAN",
        "HOTSPOT_INSPECTION",
        "LANDSLIDE_ASSESSMENT",
        "LEVEE_INSPECTION",
        "LIVESTOCK_SEARCH",
        "LOCAL_CROP_CHECK",
        "LOCAL_HOVER_SURVEY",
        "LOCAL_THERMAL_SEARCH",
        "MAPPING",
        "NIGHT_SAR",
        "PATROL",
        "PERIMETER_PATROL",
        "PEST_SCOUT",
        "PIPELINE_PATROL",
        "POST_FIRE_SWEEP",
        "POWERLINE_INSPECTION",
        "QUARRY_MAPPING",
        "RAIL_INSPECTION",
        "RETAINING_WALL_INSPECTION",
        "ROAD_CORRIDOR_INSPECTION",
        "ROAD_DEFECT_MAP",
        "ROAD_SHOULDER_MAP",
        "ROOF_INSPECTION",
        "ROOFTOP_SOLAR_SCAN",
        "SAFETY_MONITORING",
        "SAR_SEARCH",
        "SHORT_ORCHARD_CHECK",
        "SHORT_PERIMETER_PATROL",
        "SHORT_PIPELINE_PATROL",
        "SHORELINE_PATROL",
        "SITE_MAPPING",
        "SOLAR_INSPECTION",
        "THERMAL_CROP_SCAN",
        "TOWER_INSPECTION",
        "TURBINE_INSPECTION",
        "VISUAL_SOLAR_CHECK",
        "WATERLOGGING_MAP",
        "WILDLIFE_COUNT",
        "monitor_crops",
    ]

    PLAN_JSON_SCHEMA = {
        "type": "object",
        "properties": {
            "task": {"type": "string", "enum": TASK_ENUM},
            "confidence": {"type": "number"},
            "steps": {
                "type": "array",
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": [
                                "activate",
                                "fly_pattern",
                                "detect",
                                "transmit",
                                "log",
                                "if_detection",
                                "rtl",
                                "abort",
                                "arm",
                                "takeoff",
                                "land",
                                "hold_position",
                            ],
                        },
                        "device": {
                            "type": "string",
                            "enum": ["fc", "camera", "thermal", "gps", "lora", "imu"],
                        },
                        "params": {"type": "object", "additionalProperties": True},
                    },
                    "required": ["action", "device", "params"],
                    "additionalProperties": False,
                },
            },
            "warning": {"type": ["string", "null"]},
        },
        "required": ["task", "confidence", "steps", "warning"],
        "additionalProperties": False,
    }

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.behavior = config["mission_behavior"]
        self.planner_config = config["planner"]
        self.backend = "unavailable"
        self.cli_command: str | None = None
        self.encoder = create_prompt_encoder(config)
        self.retriever = MissionTemplateRetriever.from_config(config, self.encoder)
        self.last_embedding: PromptEmbedding | None = None
        self.last_retrieved_templates: list[RetrievedMissionTemplate] = []
        self.llm = self._load_model()

    def _load_model(self):
        backend = str(self.planner_config.get("backend", "auto")).lower()

        if backend in {"auto", "llama_cpp"}:
            llama_cpp_model = self._load_llama_cpp_model()
            if llama_cpp_model is not None:
                self.backend = "llama_cpp"
                return llama_cpp_model
            if backend == "llama_cpp":
                return None

        if backend in {"auto", "llama_cli"}:
            cli_command = self._resolve_cli_command()
            if cli_command is not None:
                self.backend = "llama_cli"
                self.cli_command = cli_command
                return object()

        return None

    def _load_llama_cpp_model(self):
        if Llama is None:
            return None
        try:
            return Llama(
                model_path=self.planner_config["model_path"],
                n_ctx=int(self.planner_config.get("context_tokens", 1024)),
                n_threads=4,
                verbose=False,
            )
        except Exception:
            return None

    def _resolve_cli_command(self) -> str | None:
        configured = self.planner_config.get("cli_path")
        if isinstance(configured, str) and configured.strip():
            resolved = shutil.which(configured) or configured
            if Path(resolved).exists() or shutil.which(resolved):
                return resolved

        for candidate in ("llama-cli", "llama-cli.exe"):
            resolved = shutil.which(candidate)
            if resolved:
                return resolved

        local_app_data = Path.home() / "AppData" / "Local"
        winget_root = local_app_data / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            matches = sorted(winget_root.glob("ggml.llamacpp*/llama-cli.exe"))
            if matches:
                return str(matches[-1])
        return None

    def plan(
        self,
        instruction: str,
        profile: CapabilityProfile,
        recent_missions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Return a JSON-serializable mission procedure."""
        retrieved = self._retrieve_mission_context(instruction)
        prompt = build_prompt(
            instruction,
            profile,
            recent_missions,
            self.behavior,
            retrieved_templates=[item.to_prompt_dict() for item in retrieved],
        )
        fallback = self._fallback_plan("Planner failed to generate valid output")
        if self.llm is None:
            return fallback

        result = self._run_completion(prompt)
        parsed = self._parse_json(result)
        if parsed is not None:
            return parsed

        strict_prompt = (
            prompt
            + "\nRespond with valid JSON only, no explanation. "
            + "Use the required schema exactly."
        )
        strict_result = self._run_completion(strict_prompt)
        parsed = self._parse_json(strict_result)
        if parsed is not None:
            return parsed
        return fallback

    def _run_completion(self, prompt: str) -> str:
        if self.backend == "llama_cli":
            return self._run_cli_completion(prompt)
        try:
            response = self.llm.create_completion(
                prompt=prompt,
                temperature=self.planner_config["temperature"],
                max_tokens=self.planner_config["max_tokens"],
            )
        except Exception:
            return ""
        choices = response.get("choices", [])
        if not choices:
            return ""
        return str(choices[0].get("text", "")).strip()

    def _run_cli_completion(self, prompt: str) -> str:
        if self.cli_command is None:
            return ""
        cli_args = self.planner_config.get("cli_args", [])
        if not isinstance(cli_args, list):
            cli_args = []

        command = [
            self.cli_command,
            "-m",
            self.planner_config["model_path"],
            "-p",
            prompt,
            "-n",
            str(self.planner_config["max_tokens"]),
            "-c",
            str(self.planner_config.get("context_tokens", 1024)),
            "--temp",
            str(self.planner_config["temperature"]),
            "--no-display-prompt",
            "--no-conversation",
            "--single-turn",
            "--simple-io",
            "--no-warmup",
            "--json-schema",
            json.dumps(self.PLAN_JSON_SCHEMA, separators=(",", ":")),
        ]
        command.extend(str(arg) for arg in cli_args)

        timeout = self.planner_config.get("timeout_sec", 60)
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=float(timeout),
                check=False,
            )
        except Exception:
            return ""

        output = (result.stdout or "").strip()
        if not output:
            output = (result.stderr or "").strip()
        return self._extract_json_payload(output)

    def _retrieve_mission_context(self, instruction: str) -> list[RetrievedMissionTemplate]:
        try:
            self.last_embedding = self.encoder.encode(instruction)
            self.last_retrieved_templates = self.retriever.retrieve(self.last_embedding)
        except Exception:
            self.last_embedding = None
            self.last_retrieved_templates = []
        return self.last_retrieved_templates

    @staticmethod
    def _extract_json_payload(payload: str) -> str:
        start = payload.find("{")
        end = payload.rfind("}")
        if start == -1 or end == -1 or end < start:
            return payload.strip()
        return payload[start : end + 1].strip()

    @staticmethod
    def _parse_json(payload: str) -> dict[str, Any] | None:
        payload = payload.strip()
        decoder = json.JSONDecoder()
        try:
            parsed, _ = decoder.raw_decode(payload)
        except Exception:
            return None
        if not isinstance(parsed, dict):
            return None
        parsed.setdefault("warning", None)
        parsed.setdefault("steps", [])
        parsed.setdefault("task", "UNKNOWN")
        parsed.setdefault("confidence", 0.0)
        return parsed

    @staticmethod
    def _fallback_plan(warning: str) -> dict[str, Any]:
        return {
            "task": "ABORT",
            "confidence": 0.0,
            "steps": [{"action": "rtl", "device": "fc", "params": {}}],
            "warning": warning,
        }
