"""Tests for the prompt encoder backends."""

from __future__ import annotations

import math
import unittest

from dronepy.planner.encoder import (
    DisabledPromptEncoder,
    FallbackPromptEncoder,
    HashingPromptEncoder,
    PromptEmbedding,
    create_prompt_encoder,
)


class DisabledPromptEncoderTests(unittest.TestCase):
    def test_returns_empty_vector(self) -> None:
        encoder = DisabledPromptEncoder()
        result = encoder.encode("scan the field")
        self.assertEqual(result.vector, [])
        self.assertEqual(result.backend, "disabled")
        self.assertEqual(result.dimension, 0)

    def test_no_warning(self) -> None:
        result = DisabledPromptEncoder().encode("anything")
        self.assertIsNone(result.warning)


class HashingPromptEncoderTests(unittest.TestCase):
    def test_output_dimension_matches(self) -> None:
        for dim in (16, 64, 128, 256):
            encoder = HashingPromptEncoder(dimension=dim)
            result = encoder.encode("inspect the bridge")
            self.assertEqual(len(result.vector), dim)
            self.assertEqual(result.dimension, dim)

    def test_minimum_dimension_clamp(self) -> None:
        encoder = HashingPromptEncoder(dimension=4)
        result = encoder.encode("test")
        self.assertEqual(len(result.vector), 16)

    def test_deterministic(self) -> None:
        encoder = HashingPromptEncoder(dimension=64)
        a = encoder.encode("fly north and photograph the dam")
        b = encoder.encode("fly north and photograph the dam")
        self.assertEqual(a.vector, b.vector)

    def test_different_inputs_differ(self) -> None:
        encoder = HashingPromptEncoder(dimension=64)
        a = encoder.encode("survey crops")
        b = encoder.encode("inspect bridge")
        self.assertNotEqual(a.vector, b.vector)

    def test_unit_norm(self) -> None:
        encoder = HashingPromptEncoder(dimension=128)
        result = encoder.encode("patrol the perimeter fence")
        norm = math.sqrt(sum(v * v for v in result.vector))
        self.assertAlmostEqual(norm, 1.0, places=6)

    def test_backend_label(self) -> None:
        result = HashingPromptEncoder().encode("test")
        self.assertEqual(result.backend, "hashing")

    def test_empty_input(self) -> None:
        result = HashingPromptEncoder().encode("")
        self.assertEqual(len(result.vector), 128)
        # All zeros (no tokens), norm is 0 so vector stays zeros
        self.assertTrue(all(v == 0.0 for v in result.vector))


class FallbackPromptEncoderTests(unittest.TestCase):
    def test_uses_primary_when_working(self) -> None:
        primary = HashingPromptEncoder(dimension=64)
        fallback = FallbackPromptEncoder(primary=primary)
        result = fallback.encode("scan field")
        self.assertEqual(result.backend, "hashing")
        self.assertIsNone(result.warning)

    def test_degrades_to_fallback_on_error(self) -> None:
        class BrokenEncoder:
            def encode(self, text: str) -> PromptEmbedding:
                raise RuntimeError("model file missing")

        fallback = FallbackPromptEncoder(
            primary=BrokenEncoder(),
            fallback=HashingPromptEncoder(dimension=32),
        )
        result = fallback.encode("check dam")
        self.assertEqual(result.backend, "hashing")
        self.assertIsNotNone(result.warning)
        assert result.warning is not None
        self.assertIn("primary encoder failed", result.warning)
        self.assertEqual(len(result.vector), 32)


class CreatePromptEncoderTests(unittest.TestCase):
    def _config(self, **encoder_overrides) -> dict:
        base = {
            "planner": {
                "model_path": "models/drone_slm.gguf",
                "encoder": {
                    "enabled": True,
                    "backend": "hashing",
                    "dimension": 64,
                },
            },
            "mission_behavior": {},
        }
        base["planner"]["encoder"].update(encoder_overrides)
        return base

    def test_disabled(self) -> None:
        config = self._config(enabled=False)
        encoder = create_prompt_encoder(config)
        result = encoder.encode("test")
        self.assertEqual(result.backend, "disabled")

    def test_hashing_backend(self) -> None:
        config = self._config(backend="hashing")
        encoder = create_prompt_encoder(config)
        result = encoder.encode("inspect bridge")
        self.assertEqual(result.backend, "hashing")
        self.assertEqual(len(result.vector), 64)

    def test_local_hashing_alias(self) -> None:
        config = self._config(backend="local_hashing")
        encoder = create_prompt_encoder(config)
        result = encoder.encode("test")
        self.assertEqual(result.backend, "hashing")

    def test_auto_without_model_file_falls_back(self) -> None:
        config = self._config(
            backend="auto",
            model_path="nonexistent/model.gguf",
        )
        encoder = create_prompt_encoder(config)
        result = encoder.encode("test")
        self.assertEqual(result.backend, "hashing")

    def test_missing_encoder_section_defaults_to_hashing(self) -> None:
        config = {"planner": {}, "mission_behavior": {}}
        encoder = create_prompt_encoder(config)
        result = encoder.encode("fly north")
        self.assertEqual(result.backend, "hashing")
        self.assertEqual(len(result.vector), 128)

    def test_encoder_config_not_a_dict(self) -> None:
        config = {"planner": {"encoder": "invalid"}, "mission_behavior": {}}
        encoder = create_prompt_encoder(config)
        result = encoder.encode("patrol")
        self.assertEqual(result.backend, "hashing")


if __name__ == "__main__":
    unittest.main()
