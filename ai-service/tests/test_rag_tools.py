import asyncio
import json

from app.agent_experiment import SyntheticToolWorkflow
from app.inference import InferenceBudget, InferenceCall, ProviderReply
from app.inference_metrics import InferenceMetrics
from app.medical_knowledge import (
    DeterministicHashEmbedding,
    InMemoryKnowledgeIndex,
    ingest_document,
)
from app.rag_fixtures import synthetic_documents
from app.rag_tools import synthetic_rag_registry


class NeverModel:
    def __init__(self):
        self.calls = 0

    def prepare(self, *_args):
        self.calls += 1
        raise AssertionError("model should not run")


def _registry():
    documents, approval = synthetic_documents()
    chunks = tuple(
        chunk for doc in documents for chunk in ingest_document(doc, approval)
    )
    return synthetic_rag_registry(
        InMemoryKnowledgeIndex(chunks, DeterministicHashEmbedding())
    )


def test_rag_registry_has_only_narrow_query_tool_and_cites_source_text():
    registry = _registry()
    catalog = registry.catalog(frozenset({"medical_knowledge_search"}))
    assert catalog[0]["name"] == "medical_knowledge_search"
    assert "query" in catalog[0]["input_schema"]["properties"]
    assert "account_id" not in catalog[0]["input_schema"]["properties"]
    tool = registry.get("medical_knowledge_search")
    result = asyncio.run(tool.handler(tool.validate({"query": "PMS premenstrual"})))
    payload = result.model_dump(mode="json")
    assert not payload["abstained"]
    rendered = registry.render_final(
        [{"tool": "medical_knowledge_search", "result": payload}]
    )
    assert "https://example.invalid" in rendered
    assert "not medical advice" in rendered


def test_rag_tool_abstains_for_irrelevant_queries():
    registry = _registry()
    tool = registry.get("medical_knowledge_search")
    result = asyncio.run(
        tool.handler(tool.validate({"query": "quantum orbital telescope"}))
    )
    assert result.abstained
    assert "don't have enough" in registry.render_final(
        [{"tool": tool.name, "result": result.model_dump(mode="json")}]
    )


def test_optional_rag_permissions_and_urgent_safety_precede_tools():
    model = NeverModel()
    workflow = SyntheticToolWorkflow(
        model.prepare,
        registry=_registry(),
        allowed_tools=frozenset(),
        budget=InferenceBudget(max_calls=0),
        metrics=InferenceMetrics(),
    )
    result = asyncio.run(workflow.ainvoke("I am bleeding heavily and fainted"))
    assert result["route"] == "urgent"
    assert model.calls == 0
    denied = SyntheticToolWorkflow(
        model.prepare, registry=_registry(), allowed_tools=frozenset()
    )
    assert asyncio.run(denied.ainvoke("What is PMS?"))["route"] == "general"


def test_disabled_rag_tool_is_denied_before_handler_and_falls_back():
    class ToolSelectionModel:
        calls = 0

        def prepare(self, _system, _content, _schema):
            async def send(_limit):
                self.calls += 1
                return ProviderReply(
                    json.dumps(
                        {
                            "kind": "tool",
                            "name": "medical_knowledge_search",
                            "arguments": {"query": "PMS"},
                        }
                    )
                )

            return InferenceCall("mock", "rag-auth-test", send, local=True)

    model = ToolSelectionModel()
    workflow = SyntheticToolWorkflow(
        model.prepare,
        registry=_registry(),
        allowed_tools=frozenset(),
        budget=InferenceBudget(max_calls=1),
    )
    result = asyncio.run(workflow.ainvoke("What is PMS?"))
    assert result["failure"] == "tool_denied"
    assert model.calls == 1


def test_rag_final_requires_tool_observation_when_enabled():
    registry = _registry()
    assert registry.requires_grounding(frozenset({"medical_knowledge_search"}))
    assert registry.render_final([]) is None
