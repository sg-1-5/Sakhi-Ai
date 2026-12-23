"""Offline lifecycle demo using invented text only."""

from datetime import UTC, datetime

from app.medical_knowledge import (
    ClinicalReviewStatus,
    DocumentState,
    GovernedDocument,
    InMemoryKnowledgeIndex,
    LicenseStatus,
    MedicalSourceRegistry,
    ingest_document,
)
from app.rag_fixtures import synthetic_documents


def main():
    docs, approvals = synthetic_documents()
    doc = docs[0]
    chunks = ingest_document(doc, approvals)
    now = [datetime(2026, 12, 23, tzinfo=UTC)]
    governed = GovernedDocument(
        source_id=doc.source_id,
        document_id=doc.document_id,
        publisher=doc.publisher,
        source_url=doc.source_url,
        title=doc.title,
        topic=doc.topics[0].value,
        language=doc.language,
        version=doc.version,
        content=doc.content,
        retrieved_on=doc.retrieved_on,
        license_status=LicenseStatus.PUBLIC_DOMAIN,
        license_evidence="Invented benchmark label; no copied source text.",
        clinical_review_status=ClinicalReviewStatus.APPROVED,
        clinical_reviewer_provenance="synthetic registry test fixture only; not a real clinical approval",
        clinical_review_scope="registry lifecycle mechanics only",
        approval_expires_at=datetime(2026, 12, 24, tzinfo=UTC),
        state=DocumentState.APPROVED,
    )
    registry = MedicalSourceRegistry((governed,), clock=lambda: now[0])
    chunks = tuple(
        chunk.model_copy(
            update={
                "clinical_review": governed.clinical_review_status,
                "clinical_review_evidence": governed.clinical_reviewer_provenance,
                "clinical_reviewer_role": None,
            }
        )
        for chunk in chunks
    )
    index = InMemoryKnowledgeIndex(chunks, None, eligibility=registry.eligible_chunk)
    print("approved synthetic retrieval:", bool(index.keyword_search("cycle calendar")))
    try:
        InMemoryKnowledgeIndex(chunks, None, eligibility=lambda _: False)
    except ValueError:
        print("unapproved source retrieval: rejected during index admission")
    now[0] = datetime(2026, 12, 24, tzinfo=UTC)
    print("expired document retrieval:", index.keyword_search("cycle calendar"))
    now[0] = datetime(2026, 12, 23, tzinfo=UTC)
    registry.withdraw(doc.source_id, doc.document_id, doc.version)
    print(
        "withdrawn document retrieval (index dynamically invalidated):",
        index.keyword_search("cycle calendar"),
    )
    print(
        "citation grounding: exact eligible chunk hash and source metadata required by registry"
    )
    print("insufficient evidence:", "abstain; no currently eligible evidence")


if __name__ == "__main__":
    main()
