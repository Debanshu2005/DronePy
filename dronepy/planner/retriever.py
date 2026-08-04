"""Mission-template retrieval using prompt embeddings."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

from .encoder import PromptEmbedding, PromptEncoder


@dataclass(slots=True)
class MissionTemplate:
    """A training-style mission example that can guide the planner."""

    instruction: str
    task: str
    steps: list[dict[str, Any]]
    warning: str | None
    source: str


@dataclass(slots=True)
class RetrievedMissionTemplate:
    """Similarity-ranked mission template."""

    template: MissionTemplate
    score: float

    def to_prompt_dict(self) -> dict[str, Any]:
        return {
            "instruction": self.template.instruction,
            "task": self.template.task,
            "steps": [
                {
                    "action": step.get("action", ""),
                    "device": step.get("device", ""),
                    "params": step.get("params", {}),
                }
                for step in self.template.steps[:5]
            ],
            "warning": self.template.warning,
            "score": round(self.score, 3),
        }


class MissionTemplateRetriever:
    """Retrieve similar mission examples before planner generation."""

    def __init__(
        self,
        encoder: PromptEncoder,
        templates: list[MissionTemplate],
        top_k: int = 2,
        min_score: float = 0.15,
    ) -> None:
        self.encoder = encoder
        self.templates = templates
        self.top_k = max(0, int(top_k))
        self.min_score = float(min_score)
        self._encoded_templates = [
            (template, self.encoder.encode(template.instruction).vector)
            for template in templates
        ]

    @classmethod
    def from_config(cls, config: dict[str, Any], encoder: PromptEncoder) -> "MissionTemplateRetriever":
        planner_config = config.get("planner", {})
        encoder_config = planner_config.get("encoder", {})
        if not isinstance(encoder_config, dict):
            encoder_config = {}

        paths = encoder_config.get("template_paths", [])
        if not isinstance(paths, list):
            paths = []

        templates: list[MissionTemplate] = []
        for raw_path in paths:
            templates.extend(load_templates(Path(str(raw_path))))

        return cls(
            encoder=encoder,
            templates=templates,
            top_k=int(encoder_config.get("top_k", 2)),
            min_score=float(encoder_config.get("min_score", 0.15)),
        )

    def retrieve(self, query: PromptEmbedding) -> list[RetrievedMissionTemplate]:
        if not query.vector or self.top_k == 0:
            return []

        matches: list[RetrievedMissionTemplate] = []
        for template, vector in self._encoded_templates:
            score = cosine_similarity(query.vector, vector)
            if score >= self.min_score:
                matches.append(RetrievedMissionTemplate(template=template, score=score))

        matches.sort(key=lambda item: item.score, reverse=True)
        return matches[: self.top_k]


def load_templates(path: Path) -> list[MissionTemplate]:
    """Load JSONL mission examples from a training dataset file."""
    if not path.exists():
        return []

    templates: list[MissionTemplate] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = record.get("response", {})
        if not isinstance(response, dict):
            continue
        steps = response.get("steps", [])
        if not isinstance(steps, list):
            steps = []
        templates.append(
            MissionTemplate(
                instruction=str(record.get("instruction", "")),
                task=str(response.get("task", "UNKNOWN")),
                steps=[step for step in steps if isinstance(step, dict)],
                warning=response.get("warning"),
                source=str(path),
            )
        )
    return templates


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Return cosine similarity for two vectors."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)
