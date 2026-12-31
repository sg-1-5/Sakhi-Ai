<div align="center">

# ✦ Sakhi AI

### Your cycle, your way.

**An agentic AI companion for menstrual health awareness, designed around privacy and personal understanding.**

Record your cycle. Understand the patterns you observe. Explore a more personal way to ask questions.

`Next.js` · `FastAPI` · `PostgreSQL` · `Agentic AI` · `Docker`

[Why Sakhi AI?](#why-sakhi-ai) · [Product tour](#product-tour) · [Features](#features) · [How it works](#how-it-works)

<br>

<img src="docs/screenshots/landing.webp" alt="Sakhi AI landing page with the message Your cycle, your way" width="880">

</div>

> **Hackathon prototype:** The tracking workspace is functional with fictional records. AI components and private chat persistence have been tested separately; the connected browser-to-AI workflow still needs end-to-end acceptance. The chat in these screenshots is a synthetic preview.

## Why Sakhi AI?

Imagine recording when your period begins, noticing a change in its duration, and wanting to ask a question about the pattern. Your notes, cycle records and online searches might all be in different places.

Sakhi AI brings these pieces into one private workspace. It combines a menstrual diary and understandable cycle measurements with an agentic AI architecture designed to use authorized personal context, rather than requiring users to repeat their history in every conversation.

| The problem | Sakhi AI's approach |
| :--- | :--- |
| Period dates, symptoms and bleeding records can become fragmented. | Keep structured observations and history together. |
| A calendar alone may not explain changes in recorded patterns. | Show descriptive cycle intervals and completed-period durations. |
| General questions may lack relevant personal context. | Design a conversational assistant that can retrieve only consent-authorized context and use specialized analytics. |
| Menstrual information is sensitive. | Build consent, owner-scoped access and request-bound authorization into the AI workflow. |

## Product tour

Actual screenshots of the Sakhi AI prototype, using synthetic demonstration records. Click any screenshot to open the full image.

<table>
<tr>
<td width="50%" valign="top">
<h3>📅 Your dashboard</h3>
<a href="docs/screenshots/dashboard.webp"><img src="docs/screenshots/dashboard.webp" alt="Dashboard with period start form and cycle history" width="100%"></a>
<p>Record period dates, review history, apply date filters and correct entries.</p>
</td>
<td width="50%" valign="top">
<h3>📊 Calendar &amp; insights</h3>
<a href="docs/screenshots/calendar-history.webp"><img src="docs/screenshots/calendar-history.webp" alt="Calendar and recorded cycle interval and duration charts" width="100%"></a>
<p>See recorded period dates and descriptive measurements from your historical records.</p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>📝 Your observations</h3>
<a href="docs/screenshots/observations.webp"><img src="docs/screenshots/observations.webp" alt="Symptom form with bleeding and product-use tabs" width="100%"></a>
<p>Log symptoms, severity, bleeding and menstrual product use while distinguishing unreported values from explicit zeroes.</p>
</td>
<td width="50%" valign="top">
<h3>💬 A space to ask</h3>
<a href="docs/screenshots/chat-preview.webp"><img src="docs/screenshots/chat-preview.webp" alt="Sakhi AI conversational preview with suggested questions" width="100%"></a>
<p>Explore the assistant interface. The current showcase provides fixed synthetic replies; live AI chat is not yet accepted end to end.</p>
</td>
</tr>
</table>

## Features

### Menstrual tracking workspace

| Feature | What it enables |
| :--- | :--- |
| **Account and session management** | Registration, sign-in and sign-out in the local prototype |
| **Period tracking** | Start and end dates, ongoing periods, corrections and deletions |
| **Cycle history** | Date-based filtering and paginated records |
| **Interactive calendar** | A visual history of recorded periods |
| **Historical analytics** | Average recorded cycle intervals, lengths and completed-period durations |
| **Symptom diary** | Record symptoms with date, time zone, subjective severity and an optional period link |
| **Bleeding diary** | Record flow observations, named products and replacement counts |

### Agentic AI and privacy capabilities

| Capability | What it does | Maturity |
| :--- | :--- | :--- |
| **Agentic orchestration** | Coordinates specialized analytics, retrieval and model inference | Component tested |
| **Cycle and symptom analysis** | Summarizes recorded patterns, including changes in intervals and observations | Component tested |
| **Retrieval-augmented generation (RAG)** | Retrieves relevant information for the response pipeline | Component tested; citation release disabled |
| **Conversational companion** | Provides a dedicated interface for questions about menstrual health | Synthetic preview |
| **Persistent conversations** | Atomically saves conversation turns and supports owner-scoped history | Private/test-double verification |
| **Consent-aware access** | Limits access through short-lived request-bound delegation and authorization checks | Component/private handler tested |
| **Semantic memory and reminders** | Opt-in memory and scheduling foundations | Deferred or preview only |

## How it works

### 1. Tracking and understanding

```mermaid
flowchart LR
    A["Sign in"] --> B["Log cycle and observations"]
    B --> C[("Private data store")]
    C --> D["Calendar and history"]
    D --> E["Descriptive insights"]
```

### 2. Proposed connected AI workflow

```mermaid
flowchart TD
    A["User asks a question"] --> B["Authenticated platform API"]
    B --> C{"Consent and lease valid?"}
    C -->|"No"| X["Deny access safely"]
    C -->|"Yes"| D["Issue signed request delegation"]
    D --> E["Verify service identity and replay protection"]
    E --> F["AI orchestration"]
    F --> G["Authorized historical context"]
    F --> H["Cycle and symptom analytics"]
    F --> I["Knowledge retrieval when eligible"]
    G --> J["Generate bounded response"]
    H --> J
    I --> J
    J --> K{"Authorization still valid?"}
    K -->|"No"| X
    K -->|"Yes"| L["Atomically persist authorized turn"]
    L --> M["Return response to user"]
```

The AI diagram represents the intended connected runtime. The implemented tracking workflow and synthetic chat preview do not establish live, end-to-end AI acceptance.

### System at a glance

```mermaid
flowchart LR
    U["User"] --> FE["Next.js frontend"]
    FE --> BE["FastAPI platform"]
    BE --> DB[("PostgreSQL 16")]
    BE -.->|"Signed delegation and private transport"| AI["AI service"]
    AI -.->|"Scoped context and turn requests"| BE
    AI --> TOOLS["Analytics, retrieval and provider adapters"]
```

Solid paths represent the core platform/component architecture; dashed paths are the coordinated AI integration design.

## Built with

| Layer | Technology |
| :--- | :--- |
| Frontend | Next.js, React, TypeScript |
| Platform | Python, FastAPI, SQLAlchemy |
| AI | Agentic orchestration, RAG, analytics, model provider abstraction |
| Database | PostgreSQL, Alembic migrations |
| Infrastructure | Docker, Docker Compose, Caddy |

---

<div align="center">

**Sakhi AI aims to make menstrual health awareness feel personal, private and approachable.**

<sub>For awareness, not diagnosis or treatment. Current demonstration uses synthetic data only.</sub>

</div>
