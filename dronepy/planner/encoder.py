"""Prompt embedding backends for planner routing and retrieval."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re
from typing import Any, Protocol


@dataclass(slots=True)
class PromptEmbedding:
    """Vector representation of a user instruction."""

    vector: list[float]
    backend: str
    dimension: int
    model_path: str | None = None
    warning: str | None = None


class PromptEncoder(Protocol):
    """Convert a plain-text prompt into a vector."""

    def encode(self, text: str) -> PromptEmbedding:
        """Return an embedding for the input text."""


class DisabledPromptEncoder:
    """No-op encoder used when prompt embeddings are disabled."""

    def encode(self, text: str) -> PromptEmbedding:
        return PromptEmbedding(vector=[], backend="disabled", dimension=0)


class HashingPromptEncoder:
    """Small deterministic fallback encoder with no model dependency."""

    TOKEN_RE = re.compile(r"[a-z0-9_]+")

    def __init__(self, dimension: int = 128) -> None:
        self.dimension = max(16, int(dimension))

    def encode(self, text: str) -> PromptEmbedding:
        vector = [0.0] * self.dimension
        tokens = self.TOKEN_RE.findall(text.lower())
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[bucket] += sign

        norm = math.sqrt(sum(value * value for value in vector))
        if norm:
            vector = [value / norm for value in vector]
        return PromptEmbedding(vector=vector, backend="hashing", dimension=self.dimension)


class LlamaCppPromptEncoder:
    """GGUF embedding backend, suitable for local EmbeddingGemma-style models."""

    def __init__(self, model_path: str, n_ctx: int = 512, n_threads: int = 4) -> None:
        try:
            from llama_cpp import Llama  # pyrefly: ignore[missing-import]
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError("llama-cpp-python is not installed") from exc

        self.model_path = model_path
        self.llm = Llama(
            model_path=model_path,
            embedding=True,
            n_ctx=n_ctx,
            n_threads=n_threads,
            verbose=False,
        )

    def encode(self, text: str) -> PromptEmbedding:
        response = self.llm.create_embedding(text)
        data = response.get("data", [])
        if not data:
            raise RuntimeError("embedding model returned no data")
        vector = data[0].get("embedding", [])
        if not isinstance(vector, list) or not vector:
            raise RuntimeError("embedding model returned an invalid vector")
        return PromptEmbedding(
            vector=[float(value) for value in vector],
            backend="llama_cpp",
            dimension=len(vector),
            model_path=self.model_path,
        )


class FallbackPromptEncoder:
    """Use a primary encoder, degrading to a deterministic local encoder on failure."""

    def __init__(self, primary: PromptEncoder, fallback: PromptEncoder | None = None) -> None:
        self.primary = primary
        self.fallback = fallback or HashingPromptEncoder()

    def encode(self, text: str) -> PromptEmbedding:
        try:
            return self.primary.encode(text)
        except Exception as exc:
            embedding = self.fallback.encode(text)
            embedding.warning = f"primary encoder failed: {exc}"
            return embedding


def create_prompt_encoder(config: dict[str, Any]) -> PromptEncoder:
    """Build the configured prompt encoder.

    Default behavior is intentionally useful offline: if no encoder is declared,
    prompts still become deterministic vectors through the hashing backend.
    """
    planner_config = config.get("planner", {})
    encoder_config = planner_config.get("encoder", {})
    if not isinstance(encoder_config, dict):
        encoder_config = {}

    if encoder_config.get("enabled", True) is False:
        return DisabledPromptEncoder()

    backend = str(encoder_config.get("backend", "hashing")).lower()
    dimension = int(encoder_config.get("dimension", 128))
    fallback = HashingPromptEncoder(dimension=dimension)

    if backend in {"hashing", "local_hashing"}:
        return fallback

    if backend in {"auto", "llama_cpp", "embedding_gemma", "embeddinggemma"}:
        model_path = str(encoder_config.get("model_path", "")).strip()
        if model_path and Path(model_path).exists():
            primary = LlamaCppPromptEncoder(
                model_path=model_path,
                n_ctx=int(encoder_config.get("context_tokens", 512)),
                n_threads=int(encoder_config.get("threads", 4)),
            )
            return FallbackPromptEncoder(primary=primary, fallback=fallback)
        if backend == "auto":
            return fallback

    return fallback
