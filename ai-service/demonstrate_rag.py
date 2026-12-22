"""Run invented retrieval examples without network or model-provider calls."""

import asyncio

from app.medical_knowledge import (
    DeterministicHashEmbedding,
    InMemoryKnowledgeIndex,
    ingest_document,
)
from app.rag_fixtures import synthetic_documents
from app.rag_tools import synthetic_rag_registry


def main() -> None:
    documents, approvals = synthetic_documents()
    chunks = tuple(
        chunk
        for document in documents
        for chunk in ingest_document(document, approvals)
    )
    index = InMemoryKnowledgeIndex(chunks, DeterministicHashEmbedding())
    registry = synthetic_rag_registry(index)
    tool = registry.get("medical_knowledge_search")
    assert tool is not None
    for query in (
        "How does an invented menstrual cycle topic label look?",
        "quantum orbital telescope",
    ):
        result = asyncio.run(tool.handler(tool.validate({"query": query})))
        rendered = registry.render_final(
            [{"tool": tool.name, "result": result.model_dump(mode="json")}]
        )
        print(f"Query: {query}\n{rendered}\n")


if __name__ == "__main__":
    main()
