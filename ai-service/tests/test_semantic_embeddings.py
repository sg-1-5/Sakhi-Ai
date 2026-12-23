from __future__ import annotations

import math

import pytest

from app.semantic_embeddings import (
    MINILM_MULTILINGUAL,
    MULTILINGUAL_E5_SMALL,
    SentenceTransformerEmbeddingProvider,
)


class FakeModel:
    def __init__(self, *, dim=384, vector=None):
        self.dim = dim
        self.vector = vector
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.append((tuple(texts), kwargs))
        vector = self.vector or [1.0] + [0.0] * (self.dim - 1)
        return [vector for _ in texts]


def _provider(
    tmp_path, spec=MINILM_MULTILINGUAL, *, provider_kwargs=None, **factory_kwargs
):
    snapshot = tmp_path / spec.revision
    snapshot.mkdir()
    (snapshot / "config.json").write_text("{}", encoding="utf-8")
    models = []

    def factory(path, **kwargs):
        model = FakeModel(**factory_kwargs)
        models.append((path, kwargs, model))
        return model

    return (
        SentenceTransformerEmbeddingProvider(
            spec,
            snapshot,
            batch_size=2,
            model_factory=factory,
            **(provider_kwargs or {}),
        ),
        models,
    )


def test_model_specs_are_full_immutable_revisions_and_384d():
    assert len(MINILM_MULTILINGUAL.revision) == 40
    assert len(MULTILINGUAL_E5_SMALL.revision) == 40
    assert MINILM_MULTILINGUAL.dimensions == MULTILINGUAL_E5_SMALL.dimensions == 384
    with pytest.raises(ValueError, match="full immutable"):
        type(MINILM_MULTILINGUAL)("bad", "model", "abc")


def test_provider_is_lazy_local_only_cpu_normalized_and_batch_bounded(tmp_path):
    provider, created = _provider(tmp_path)
    assert not created
    vectors = provider.embed_passages(("one", "two", "three"))
    assert len(created) == 1
    assert created[0][1] == {
        "device": "cpu",
        "local_files_only": True,
        "trust_remote_code": False,
        "revision": MINILM_MULTILINGUAL.revision,
    }
    assert len(created[0][2].calls) == 2
    assert all(math.isclose(math.hypot(*vector), 1.0) for vector in vectors)
    assert all(call[1]["normalize_embeddings"] is True for call in created[0][2].calls)


def test_e5_uses_distinct_query_and_passage_prefixes(tmp_path):
    provider, created = _provider(tmp_path, MULTILINGUAL_E5_SMALL)
    provider.embed_query("हिंदी query")
    provider.embed_passage("हिंदी passage")
    first, second = created[0][2].calls
    assert first[0] == ("query: हिंदी query",)
    assert second[0] == ("passage: हिंदी passage",)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"dim": 3}, "dimension"),
        ({"vector": [float("nan")] + [0.0] * 383}, "non-finite"),
        ({"vector": [0.5] + [0.0] * 383}, "unit normalized"),
    ],
)
def test_provider_rejects_bad_vectors(tmp_path, kwargs, message):
    provider, _ = _provider(tmp_path, **kwargs)
    with pytest.raises(ValueError, match=message):
        provider.embed_query("query")


def test_provider_requires_explicit_pinned_snapshot_and_bounded_input(tmp_path):
    with pytest.raises(ValueError, match="absolute local path"):
        SentenceTransformerEmbeddingProvider(MINILM_MULTILINGUAL, "relative/path")
    provider, _ = _provider(tmp_path, provider_kwargs={"max_input_chars": 4})
    with pytest.raises(ValueError, match="character limit"):
        provider.embed_query("12345")
