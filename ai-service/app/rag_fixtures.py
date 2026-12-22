"""Invented non-medical records for retrieval mechanics, never health advice."""

import hashlib
from datetime import date

from app.medical_knowledge import (
    ApprovedDocument,
    ClinicalReviewStatus,
    LicenseStatus,
    ReferenceDocument,
    SourceApproval,
    SourceApprovalRegistry,
    Topic,
    normalize_text,
)


def synthetic_documents() -> tuple[
    tuple[ReferenceDocument, ...], SourceApprovalRegistry
]:
    items = (
        ("cycles", Topic.MENSTRUAL_CYCLES, "menstrual cycles calendar cycle cycle-day"),
        (
            "irregular",
            Topic.IRREGULAR_PERIODS,
            "irregular periods cycle variation calendar",
        ),
        ("bleeding", Topic.BLEEDING, "bleeding flow observation record"),
        ("leakage", Topic.LEAKAGE, "leakage products comfort"),
        ("cramps", Topic.CRAMPS, "cramps discomfort comfort"),
        ("hygiene", Topic.MENSTRUAL_HYGIENE, "menstrual hygiene products cleaning"),
        ("pms", Topic.PMS, "PMS premenstrual symptoms"),
        ("pcos", Topic.PCOS_AWARENESS, "PCOS awareness education"),
        ("wellness", Topic.GENERAL_WELLNESS, "general wellness self-care support"),
    )
    source_id = "synthetic_eval"
    url = "https://example.invalid/synthetic-rag-fixture"
    documents = tuple(
        ReferenceDocument(
            document_id=f"eval-{name}",
            source_id=source_id,
            source_url=url,
            publisher="Synthetic evaluation fixture",
            title=f"Synthetic topic label: {topic.value}",
            version="fixture-v1",
            license_status=LicenseStatus.PUBLIC_DOMAIN,
            license_evidence="Invented benchmark text; contains no copied source material.",
            retrieved_on=date(2026, 12, 23),
            clinical_review=ClinicalReviewStatus.NOT_REVIEWED,
            content=f"Synthetic retrieval label for {topic.value}. Query terms: {terms}. This is not medical content.",
            topics=(topic,),
        )
        for name, topic, terms in items
    )
    approval = SourceApproval(
        source_id=source_id,
        allowed_urls=(url,),
        license_status=LicenseStatus.PUBLIC_DOMAIN,
        license_evidence="Invented benchmark text; contains no copied source material.",
        allow_unreviewed=True,
        approved_documents=tuple(
            ApprovedDocument(
                document_id=doc.document_id,
                source_url=doc.source_url,
                title=doc.title,
                publisher=doc.publisher,
                version=doc.version,
                language=doc.language,
                retrieved_on=doc.retrieved_on,
                topics=doc.topics,
                clinical_review=doc.clinical_review,
                clinical_review_evidence=doc.clinical_review_evidence,
                clinical_reviewer_role=doc.clinical_reviewer_role,
                normalized_content_sha256=hashlib.sha256(
                    normalize_text(doc.content).encode("utf-8")
                ).hexdigest(),
            )
            for doc in documents
        ),
    )
    return documents, SourceApprovalRegistry((approval,))


RAG_EVALUATION_CASES = (
    {"query": "calendar cycle days menstrual", "relevant": "eval-cycles"},
    {"query": "irregular periods variation", "relevant": "eval-irregular"},
    {"query": "bleeding flow record", "relevant": "eval-bleeding"},
    {"query": "leakage comfort products", "relevant": "eval-leakage"},
    {"query": "cramps discomfort", "relevant": "eval-cramps"},
    {"query": "menstrual hygiene cleaning", "relevant": "eval-hygiene"},
    {"query": "PMS premenstrual", "relevant": "eval-pms"},
    {"query": "PCOS awareness education", "relevant": "eval-pcos"},
    {"query": "general wellness support", "relevant": "eval-wellness"},
    {"query": "quantum orbital telescope", "relevant": None},
)
