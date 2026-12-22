"""Optional, local-only multilingual sentence-transformer embeddings."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class EmbeddingModelSpec:
    key: str
    model_id: str
    revision: str
    dimensions: int = 384
    query_prefix: str = ""
    passage_prefix: str = ""

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{40}", self.revision):
            raise ValueError("Model revision must be a full immutable Hub commit hash.")
        if self.dimensions < 1 or not self.key or not self.model_id:
            raise ValueError("Model identity and dimensions must be valid.")


MINILM_MULTILINGUAL = EmbeddingModelSpec(
    key="paraphrase-multilingual-MiniLM-L12-v2",
    model_id="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    revision="e8f8c211226b894fcb81acc59f3b34ba3efd5f42",
)
MULTILINGUAL_E5_SMALL = EmbeddingModelSpec(
    key="multilingual-e5-small",
    model_id="intfloat/multilingual-e5-small",
    revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
    query_prefix="query: ",
    passage_prefix="passage: ",
)
MODEL_SPECS = {
    MINILM_MULTILINGUAL.key: MINILM_MULTILINGUAL,
    MULTILINGUAL_E5_SMALL.key: MULTILINGUAL_E5_SMALL,
}


ModelFactory = Callable[..., object]


class SentenceTransformerEmbeddingProvider:
    """CPU embeddings from an explicitly provisioned snapshot; never downloads."""

    def __init__(
        self,
        spec: EmbeddingModelSpec,
        local_model_path: str | Path,
        *,
        batch_size: int = 16,
        max_items: int = 256,
        max_input_chars: int = 8000,
        model_factory: ModelFactory | None = None,
    ) -> None:
        path = Path(local_model_path).expanduser()
        if not path.is_absolute():
            raise ValueError("Model path must be an explicit absolute local path.")
        if not 1 <= batch_size <= 64 or not 1 <= max_items <= 1024:
            raise ValueError("Embedding batch bounds are invalid.")
        if not 1 <= max_input_chars <= 32_000:
            raise ValueError("Embedding input bound is invalid.")
        self.spec = spec
        self.local_model_path = path.resolve()
        self.batch_size = batch_size
        self.max_items = max_items
        self.max_input_chars = max_input_chars
        self._model_factory = model_factory
        self._model: object | None = None

    def _load(self) -> object:
        if self._model is None:
            path = self.local_model_path
            if not path.is_dir() or path.name != self.spec.revision:
                raise ValueError(
                    "Local model path must be the pinned revision snapshot directory."
                )
            if not (path / "config.json").is_file():
                raise ValueError("Pinned local model snapshot is missing config.json.")
            factory = self._model_factory
            if factory is None:
                try:
                    from sentence_transformers import SentenceTransformer
                except ImportError as exc:
                    raise RuntimeError(
                        "Sentence Transformers is optional and must be installed for local model inference."
                    ) from exc
                factory = SentenceTransformer
            self._model = factory(
                str(path),
                device="cpu",
                local_files_only=True,
                trust_remote_code=False,
                revision=self.spec.revision,
            )
        return self._model

    def embed(self, text: str) -> tuple[float, ...]:
        return self.embed_passage(text)

    def embed_query(self, text: str) -> tuple[float, ...]:
        return self._encode((self.spec.query_prefix + self._validate_text(text),))[0]

    def embed_passage(self, text: str) -> tuple[float, ...]:
        return self._encode((self.spec.passage_prefix + self._validate_text(text),))[0]

    def embed_passages(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        if len(texts) > self.max_items:
            raise ValueError("Embedding batch exceeds its item limit.")
        prepared = tuple(
            self.spec.passage_prefix + self._validate_text(t) for t in texts
        )
        return self._encode(prepared)

    def _validate_text(self, text: str) -> str:
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > self.max_input_chars
        ):
            raise ValueError(
                "Embedding input must be nonempty and within its character limit."
            )
        return text

    def _encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        if len(texts) > self.max_items:
            raise ValueError("Embedding batch exceeds its item limit.")
        if not texts:
            return ()
        model = self._load()
        encode = model.encode
        vectors: list[tuple[float, ...]] = []
        for start in range(0, len(texts), self.batch_size):
            encoded = encode(
                list(texts[start : start + self.batch_size]),
                batch_size=self.batch_size,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            rows = encoded.tolist() if hasattr(encoded, "tolist") else encoded
            for row in rows:
                vector = tuple(float(value) for value in row)
                if len(vector) != self.spec.dimensions:
                    raise ValueError(
                        "Embedding dimension does not match the pinned model spec."
                    )
                if not all(math.isfinite(value) for value in vector):
                    raise ValueError("Embedding contains a non-finite value.")
                norm = math.sqrt(sum(value * value for value in vector))
                if not math.isfinite(norm) or abs(norm - 1.0) > 1e-3:
                    raise ValueError(
                        "Model embeddings must be finite and unit normalized."
                    )
                vectors.append(vector)
        if len(vectors) != len(texts):
            raise ValueError("Model returned an unexpected embedding batch size.")
        return tuple(vectors)
