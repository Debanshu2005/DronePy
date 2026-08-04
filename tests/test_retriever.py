"""Tests for the mission template retriever."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from dronepy.planner.encoder import HashingPromptEncoder, PromptEmbedding
from dronepy.planner.retriever import (
    MissionTemplate,
    MissionTemplateRetriever,
    RetrievedMissionTemplate,
    cosine_similarity,
    load_templates,
)


def _template(instruction: str, task: str = "PATROL") -> MissionTemplate:
    return MissionTemplate(
        instruction=instruction,
        task=task,
        steps=[{"action": "takeoff", "device": "fc", "params": {"alt": 30}}],
        warning=None,
        source="test",
    )


class CosineTests(unittest.TestCase):
    def test_identical_vectors(self) -> None:
        v = [1.0, 0.0, 0.0]
        self.assertAlmostEqual(cosine_similarity(v, v), 1.0)

    def test_orthogonal_vectors(self) -> None:
        a = [1.0, 0.0]
        b = [0.0, 1.0]
        self.assertAlmostEqual(cosine_similarity(a, b), 0.0)

    def test_opposite_vectors(self) -> None:
        a = [1.0, 0.0]
        b = [-1.0, 0.0]
        self.assertAlmostEqual(cosine_similarity(a, b), -1.0)

    def test_empty_vectors(self) -> None:
        self.assertEqual(cosine_similarity([], []), 0.0)

    def test_mismatched_lengths(self) -> None:
        self.assertEqual(cosine_similarity([1.0], [1.0, 2.0]), 0.0)

    def test_zero_vector(self) -> None:
        self.assertEqual(cosine_similarity([0.0, 0.0], [1.0, 0.0]), 0.0)


class LoadTemplatesTests(unittest.TestCase):
    def test_loads_valid_jsonl(self) -> None:
        records = [
            {
                "instruction": "patrol the fence",
                "response": {
                    "task": "PATROL",
                    "steps": [{"action": "takeoff", "device": "fc", "params": {}}],
                    "warning": None,
                },
            },
            {
                "instruction": "inspect bridge",
                "response": {
                    "task": "BRIDGE_INSPECTION",
                    "steps": [{"action": "fly_pattern", "device": "camera", "params": {}}],
                    "warning": "windy",
                },
            },
        ]
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, encoding="utf-8"
        ) as f:
            for r in records:
                f.write(json.dumps(r) + "\n")
            path = f.name

        try:
            templates = load_templates(__import__("pathlib").Path(path))
            self.assertEqual(len(templates), 2)
            self.assertEqual(templates[0].task, "PATROL")
            self.assertEqual(templates[1].warning, "windy")
        finally:
            os.unlink(path)

    def test_skips_malformed_lines(self) -> None:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, encoding="utf-8"
        ) as f:
            f.write("not json\n")
            f.write(json.dumps({"instruction": "a", "response": {"task": "X"}}) + "\n")
            path = f.name

        try:
            templates = load_templates(__import__("pathlib").Path(path))
            self.assertEqual(len(templates), 1)
        finally:
            os.unlink(path)

    def test_missing_file_returns_empty(self) -> None:
        templates = load_templates(__import__("pathlib").Path("nonexistent.jsonl"))
        self.assertEqual(templates, [])


class RetrieverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.encoder = HashingPromptEncoder(dimension=64)
        self.templates = [
            _template("patrol the perimeter fence"),
            _template("inspect the old bridge", task="BRIDGE_INSPECTION"),
            _template("survey the crop field", task="CROP_SURVEY"),
        ]
        self.retriever = MissionTemplateRetriever(
            encoder=self.encoder,
            templates=self.templates,
            top_k=2,
            min_score=0.0,  # accept everything so tests are deterministic
        )

    def test_retrieve_returns_top_k(self) -> None:
        query = self.encoder.encode("patrol the fence line")
        results = self.retriever.retrieve(query)
        self.assertLessEqual(len(results), 2)
        self.assertIsInstance(results[0], RetrievedMissionTemplate)

    def test_retrieve_sorted_by_score_desc(self) -> None:
        query = self.encoder.encode("survey crops")
        results = self.retriever.retrieve(query)
        if len(results) >= 2:
            self.assertGreaterEqual(results[0].score, results[1].score)

    def test_empty_query_returns_empty(self) -> None:
        empty = PromptEmbedding(vector=[], backend="test", dimension=0)
        results = self.retriever.retrieve(empty)
        self.assertEqual(results, [])

    def test_top_k_zero(self) -> None:
        retriever = MissionTemplateRetriever(
            encoder=self.encoder,
            templates=self.templates,
            top_k=0,
        )
        query = self.encoder.encode("patrol fence")
        results = retriever.retrieve(query)
        self.assertEqual(results, [])

    def test_min_score_filters(self) -> None:
        retriever = MissionTemplateRetriever(
            encoder=self.encoder,
            templates=self.templates,
            top_k=10,
            min_score=0.999,  # only near-identical matches pass
        )
        query = self.encoder.encode("completely unrelated text about cooking")
        results = retriever.retrieve(query)
        # Very few or zero matches at such a high threshold
        self.assertLessEqual(len(results), 1)

    def test_to_prompt_dict(self) -> None:
        query = self.encoder.encode("patrol fence")
        results = self.retriever.retrieve(query)
        if results:
            d = results[0].to_prompt_dict()
            self.assertIn("instruction", d)
            self.assertIn("task", d)
            self.assertIn("steps", d)
            self.assertIn("score", d)
            self.assertIsInstance(d["score"], float)


class RetrieverFromConfigTests(unittest.TestCase):
    def test_from_config_with_template_paths(self) -> None:
        records = [
            {
                "instruction": "patrol the river bank",
                "response": {
                    "task": "PATROL",
                    "steps": [{"action": "takeoff", "device": "fc", "params": {}}],
                    "warning": None,
                },
            }
        ]
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, encoding="utf-8"
        ) as f:
            for r in records:
                f.write(json.dumps(r) + "\n")
            path = f.name

        try:
            encoder = HashingPromptEncoder(dimension=64)
            config = {
                "planner": {
                    "encoder": {
                        "template_paths": [path],
                        "top_k": 3,
                        "min_score": 0.1,
                    }
                }
            }
            retriever = MissionTemplateRetriever.from_config(config, encoder)
            self.assertEqual(len(retriever.templates), 1)
            self.assertEqual(retriever.top_k, 3)
        finally:
            os.unlink(path)

    def test_from_config_empty(self) -> None:
        encoder = HashingPromptEncoder()
        config = {"planner": {}}
        retriever = MissionTemplateRetriever.from_config(config, encoder)
        self.assertEqual(len(retriever.templates), 0)


if __name__ == "__main__":
    unittest.main()
