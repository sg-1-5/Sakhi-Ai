"""Invented multilingual labels for retrieval mechanics, not medical content."""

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

_LABELS = (
    (
        "calendar",
        Topic.MENSTRUAL_CYCLES,
        "calendar cycle day label",
        "काल्पनिक लेबल चक्र कैलेंडर दिन संख्या",
        "kalpanik label cycle ka calendar aur day count",
    ),
    (
        "cleaning",
        Topic.MENSTRUAL_HYGIENE,
        "cleaning product care label",
        "काल्पनिक लेबल सफाई उत्पाद देखभाल",
        "kalpanik label cleaning product ki care",
    ),
    (
        "comfort",
        Topic.GENERAL_WELLNESS,
        "comfort rest support label",
        "काल्पनिक लेबल आराम विश्राम सहयोग",
        "kalpanik label comfort rest aur support",
    ),
)

_LANGUAGES = (("en", 2), ("hi", 3), ("hi-Latn", 4))


def synthetic_multilingual_documents() -> tuple[
    tuple[ReferenceDocument, ...], SourceApprovalRegistry
]:
    source_id = "synthetic_semantic_eval"
    url = "https://example.invalid/synthetic-multilingual-fixture"
    docs = []
    for key, topic, english, hindi, hinglish in _LABELS:
        labels = (english, hindi, hinglish)
        for (language, ordinal), label in zip(_LANGUAGES, labels, strict=True):
            docs.append(
                ReferenceDocument(
                    document_id=f"semantic-{key}-{language.lower().replace('-', '-')}",
                    source_id=source_id,
                    source_url=url,
                    publisher="Invented multilingual benchmark",
                    title=f"Invented {key} label ({language})",
                    version="synthetic-v1",
                    language=language,
                    license_status=LicenseStatus.PUBLIC_DOMAIN,
                    license_evidence="Invented benchmark label; no copied source text.",
                    retrieved_on=date(2026, 12, 23),
                    clinical_review=ClinicalReviewStatus.NOT_REVIEWED,
                    content=f"Synthetic label {key}: {label}. Fixture number {ordinal}.",
                    topics=(topic,),
                )
            )
    approved = tuple(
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
        for doc in docs
    )
    registry = SourceApprovalRegistry(
        (
            SourceApproval(
                source_id=source_id,
                allowed_urls=(url,),
                license_status=LicenseStatus.PUBLIC_DOMAIN,
                license_evidence="Invented benchmark label; no copied source text.",
                allow_unreviewed=True,
                approved_documents=approved,
            ),
        )
    )
    return tuple(docs), registry


SEMANTIC_EVALUATION_CASES = (
    {
        "language": "en",
        "query": "calendar cycle day label",
        "relevant": "semantic-calendar-en",
    },
    {
        "language": "hi",
        "query": "चक्र कैलेंडर दिन संख्या लेबल",
        "relevant": "semantic-calendar-hi",
    },
    {
        "language": "hi-Latn",
        "query": "cycle ka calendar aur day count label",
        "relevant": "semantic-calendar-hi-latn",
    },
    {
        "language": "en",
        "query": "cleaning product care label",
        "relevant": "semantic-cleaning-en",
    },
    {
        "language": "hi",
        "query": "सफाई उत्पाद देखभाल लेबल",
        "relevant": "semantic-cleaning-hi",
    },
    {
        "language": "hi-Latn",
        "query": "product ki cleaning aur care label",
        "relevant": "semantic-cleaning-hi-latn",
    },
    {
        "language": "en",
        "query": "comfort rest support label",
        "relevant": "semantic-comfort-en",
    },
    {
        "language": "hi",
        "query": "आराम विश्राम सहयोग लेबल",
        "relevant": "semantic-comfort-hi",
    },
    {
        "language": "hi-Latn",
        "query": "comfort rest aur support label",
        "relevant": "semantic-comfort-hi-latn",
    },
    {"language": "en", "query": "quantum orbital telescope", "relevant": None},
    {"language": "hi", "query": "दूरबीन क्वांटम अंतरिक्ष", "relevant": None},
    {"language": "hi-Latn", "query": "quantum orbit telescope", "relevant": None},
)
