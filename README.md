<div align="center">

# ✦ Sakhi AI

### Your cycle, your way.

**A privacy-first, agentic AI companion for menstrual health awareness.**

Track your cycle. Understand your recorded patterns. Ask questions with greater confidence.

[Repository](https://github.com/sg-1-5/Sakhi-Ai) · [Features](#features) · [Prototype](#prototype-showcase) · [Architecture](#system-architecture) · [Getting started](#getting-started)

`Next.js` · `TypeScript` · `FastAPI` · `PostgreSQL` · `Docker` · `Agentic AI`

<img src="docs/screenshots/landing.webp" alt="Sakhi AI landing page: Your cycle, your way" width="900">

</div>

> **Hackathon MVP status:** The menstrual tracking prototype is functional with synthetic data. The AI and platform components have been tested independently, with a persistent chat path verified using an AI test double. Actual authenticated browser-to-AI integration and release acceptance are still pending. This is not a medical device or a diagnosis service.

## Problem statement

Menstrual health information is often fragmented between period trackers, notes, searches and conversations. A person may know when their period began but struggle to see how their recorded symptoms, cycle intervals and bleeding observations relate over time. Generic chatbots may lack personal context, while sharing sensitive information with an AI system introduces privacy concerns.

**How might we empower people to understand their own menstrual records through an accessible, context-aware assistant, while keeping consent and control over sensitive information at the centre of the experience?**

Sakhi AI brings structured tracking, understandable analytics and an agentic conversational architecture into one supportive interface.

## Why Sakhi AI?

- **More than a calendar:** record periods, symptoms and bleeding/product-use observations in one place.
- **Context-aware by design:** authorized, bounded historical context is intended to support relevant answers rather than generic responses.
- **Privacy-first architecture:** scoped consent, request-bound authorization, private service communication and restricted database roles.
- **Honest interpretation:** observed measurements are not predictions or diagnoses; missing records are not treated as zero.
- **User control:** correct records, review history and withdraw consent. Advanced memory and external delivery remain disabled for this release.

## Features

| Feature | Capability | Status |
| --- | --- | --- |
| Authentication | Account registration, login, logout and session management | Prototype implemented; deployed-demo mode restricts access |
| Period tracking | Start/end dates, ongoing periods, correction and deletion | Prototype implemented |
| Cycle history | Date filtering, paginated history and chronological records | Prototype implemented |
| Calendar and statistics | Recorded period dates, interval averages and completed-period duration | Prototype implemented |
| Symptom diary | Date, time zone, optional period link and subjective severity | Prototype implemented |
| Bleeding and product-use diary | Structured observations, product type and replacement count | Prototype implemented |
| Cycle and symptom analytics | Compare recorded patterns and summarize authorized observations | AI component tested |
| Conversational interface | Language selection, suggested questions and synthetic response preview | Prototype preview |
| Agentic orchestration | Request routing, context retrieval, bounded inference and response safeguards | AI component tested |
| Retrieval-augmented generation (RAG) | Keyword/semantic retrieval components and citation eligibility checks | Component tested; governed citations disabled |
| Persistent conversations | Atomic message-pair storage, replay receipts and owner-scoped history | Private handler and AI test-double verification |
| Consent-aware processing | Request-bound leases, consent revision checks and withdrawal handling | Runtime foundations and focused verification |
| Semantic memory | Opt-in recall, correction, expiry and purge | Incomplete; disabled |
| Reminders | Scheduling concepts and synthetic preview | Mock-only; no external delivery |
| Connected browser-to-AI chat | Secure real service exchange with persistent conversation | Pending combined acceptance |

## Prototype showcase

All screenshots below are from the actual Sakhi AI prototype and show fictional demonstration records.

### 1. Dashboard — a quiet space for your records

Record an ongoing period, review previous cycles, filter by dates and make corrections.

<img src="docs/screenshots/dashboard.webp" alt="Dashboard with record-period form and cycle history" width="900">

### 2. Calendar and cycle analytics

View recorded period dates and descriptive historical measurements. The illustrated 28-day interval and 5-day duration are measurements of sample records, not predictions or clinical assessments.

<img src="docs/screenshots/calendar-history.webp" alt="Calendar showing recorded dates and historical interval and duration charts" width="760">

### 3. Symptoms and bleeding observations

Record what you notice with optional links to a period, a date and subjective severity. An unreported value is distinct from an explicit zero or no observation.

<img src="docs/screenshots/observations.webp" alt="Symptom observation form with bleeding and product-use tab" width="900">

### 4. Conversational companion

A dedicated chat interface with suggested questions, reply-language selection and a conversation-clear control. The screenshot shows fixed synthetic preview responses, not a live AI conversation.

<img src="docs/screenshots/chat-preview.webp" alt="Sakhi AI synthetic chatbot preview" width="900">

## User journey

```mermaid
flowchart LR
    A["Sign in"] --> B["Record period and observations"]
    B --> C["Review calendar and statistics"]
    C --> D["Ask a question"]
    D --> E["Consent and authorization"]
    E --> F["Bounded context and AI orchestration"]
    F --> G["Safe, context-aware response"]
    G --> H["Persist authorized conversation"]
    H --> D
```

The final four stages represent the connected AI design. The current showcase uses synthetic previews; full service-to-service acceptance is pending.

## System architecture

```mermaid
flowchart TB
    U["User browser"] --> FE["Next.js frontend"]
    FE -->|"Authenticated API requests"| BE["FastAPI platform backend"]
    BE -->|"Owner-scoped reads and writes"| DB[("PostgreSQL 16")]
    BE -. "Signed delegation + authenticated private transport" .-> AI["FastAPI AI service"]
    AI -. "Scoped calls + mTLS" .-> P["Private platform API"]
    P -->|"Lease, consent, context and turn persistence"| DB
    AI --> OR["Agent orchestration"]
    OR --> AN["Cycle and symptom analytics"]
    OR --> RAG["Retrieval components"]
    OR --> LLM["Model provider abstraction"]
    AI -. "Restricted replay storage" .-> DB
```

Solid arrows depict the platform and component architecture; dashed arrows identify coordinated runtime integration paths that still require end-to-end release verification. The mock provider is the safe default; configured local-model inference is a separate verification task.

### How the agentic flow is designed

1. Authenticate the user and validate the request.
2. Check active synthetic-processing consent and create a request-bound authorization lease.
3. Issue short-lived, signed, request-bound delegation to the private AI service.
4. Verify service identity, delegation signature, expiry and replay status.
5. Retrieve only bounded context permitted by the lease.
6. Route the query through relevant analytics and retrieval components.
7. Generate a bounded response, with authorization and citation eligibility checks.
8. Atomically persist the authorized turn and return it to the user.

The design fails closed when a required trust check or service is unavailable. It does not authorize diagnosis, treatment recommendations, real-user health-data processing or unverified citation release.

## What makes it different?

| Capability | Conventional tracker (typical) | General-purpose chatbot (typical) | Sakhi AI design |
| --- | --- | --- | --- |
| Structured period and symptom history | Primary focus | Requires user-provided context | Integrated |
| Conversational support | Varies by product | Primary focus | Purpose-built companion |
| Explicit distinction between missing and zero observations | Varies | Depends on prompt | Data model and UI semantics |
| Consent-based context retrieval | Varies | Depends on integration | Request-bound authorization design |
| AI orchestration and record analytics | Varies | General-purpose reasoning | Domain-specific tools and bounded context |
| Private service identity and replay controls | Product-dependent | Product-dependent | Explicit runtime security architecture |

This is a conceptual comparison of product categories, not a feature audit of named competitors or a claim of market exclusivity.

## Tech stack

| Layer | Technologies |
| --- | --- |
| Frontend | Next.js, React, TypeScript |
| Platform backend | Python, FastAPI, SQLAlchemy |
| AI service | Python, FastAPI, agent orchestration, provider abstraction, retrieval and analytics |
| Database | PostgreSQL 16 |
| Schema migrations | Alembic |
| Shared API contracts | OpenAPI, JSON Schema, synthetic fixtures |
| Security | Hashed session tokens, RS256 request-bound delegation, scoped service credentials, mutual TLS, restricted PostgreSQL roles |
| Infrastructure | Docker, Docker Compose, Caddy HTTPS reverse proxy for restricted demo |
| Quality assurance | pytest, Ruff, TypeScript checks, ESLint, frontend unit tests, browser acceptance and GitHub Actions |

## Privacy, safety and data integrity

- Owner-scoped records and private APIs are separated from the public frontend.
- Consent events and authorization leases bind AI processing to the requesting session and permitted data.
- Signed delegation and restricted replay storage are intended to prevent repeated or misbound AI requests.
- The private listener has verified trusted synthetic client certificates in isolated mTLS tests.
- Database constraints protect period ordering/overlap and named-product requirements for replacement counts.
- Atomic persistence and idempotency receipts are designed to prevent duplicate conversation turns.
- Restricted deployment mode uses a dedicated synthetic database, fixed demo account and server-side write restrictions.
- No real health information should be entered in the demonstration. Sakhi AI is not a medical professional and does not provide diagnosis or clinical advice.

## Engineering validation

The following results were reported across separate developer checkpoints; they are not a single end-to-end release test report:

| Area | Reported milestone |
| --- | --- |
| AI regression suite | 694 tests passed |
| Backend restricted-role PostgreSQL suite | 118 tests passed |
| Shared contract tests | 6 passed; 89 component schemas validated |
| Frontend unit tests | 30 passed |
| AI retrieval evaluation | 270 synthetic retrieval executions reported |
| Private transport | Trusted mTLS certificate accepted; missing and untrusted certificates rejected in isolated tests |
| Atomic append | Identical concurrent appends returned the same receipt; changed payload and withdrawn consent denied in focused tests |

Review current CI and the build logs before relying on any milestone. The actual browser-to-AI connected flow has **not** yet passed acceptance.

## Getting started

### Prerequisites

- Git
- Docker Engine or Docker Desktop with Compose v2
- A local environment for synthetic testing only

### Get the source

```bash
git clone https://github.com/sg-1-5/Sakhi-Ai.git
cd Sakhi-Ai
git fetch origin
git switch develop
```

Use the reviewed branch appropriate to your work. The default branch may lag the current integration branch.

### Configure and run locally

Follow the environment setup and migration instructions in the repository's current documentation. Use separate disposable PostgreSQL credentials and never commit passwords, private keys, tokens or real health data.

Once required environment variables have been configured:

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Open the frontend at the port defined by the active Compose configuration. To stop the local stack while preserving its volumes:

```bash
docker compose down
```

These are general Compose entry points, not a verified fresh-clone installation script. The exact environment variables, ports and test setup depend on the checked-out revision.

### Deployment and verification

See the [deployment runbook](deployment/README.md) for the restricted synthetic demo, HTTPS access, backup, restoration and rollback procedures.

Before deploying connected chat, complete and review:

- Authenticated backend-to-AI and AI-to-backend service transport.
- Actual browser-to-AI response and persistent-history acceptance.
- Cross-account isolation, consent withdrawal, replay and failure-path testing.
- Hosted CI, live HTTPS and access restrictions, secret handling, and backup/restore verification.
- Approval from both developers.

Do not enable real-user processing, advanced memory, unverified citations or external notifications for the hackathon release.

## Project structure

Key areas of the repository:

```text
Sakhi-Ai/
├── frontend/       # Next.js interface
├── backend/        # Platform APIs, persistence and authentication
├── ai-service/     # AI orchestration, analytics and retrieval
├── contracts/     # Shared OpenAPI contract and fixtures
├── deployment/    # Restricted-demo setup and operational runbook
└── docs/          # Design decisions, specifications and build logs
```

## Roadmap

- Complete the secure connected synthetic chatbot flow and combined acceptance.
- Conduct a consent-based, independently reviewed pilot after appropriate safety and privacy validation.
- Complete the semantic-memory lifecycle, retention and purge before enabling it.
- Integrate reviewed knowledge sources and governed citations.
- Evaluate multilingual access, usability and responsible reminder delivery.
- Establish production monitoring, reliability and operational readiness.

## Team

| Developer | Responsibility |
| --- | --- |
| **Dev Khunger** | AI architecture, orchestration, analytics, retrieval, signed delegation verification and integration |
| **Stuti Garg** | Frontend, platform backend, database persistence, consent and authorization, deployment preparation |

<div align="center">

**Sakhi AI — Built for comfort, designed for trust.**

A hackathon prototype for menstrual health awareness, not a substitute for professional care.

</div>
