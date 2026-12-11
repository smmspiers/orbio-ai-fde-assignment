# Architecture — Grupo Sazón Screening Agent

How the screening agent is built, and why. The screening process itself (stages, fields, edge cases, outcomes, tone) is in [process-design.md](process-design.md); setup and results are in the [README](../README.md).

## 1. The real problem

| Client pain | What the solution does |
|---|---|
| 60% of candidates don't answer calls | **Async, messaging-first** chat that applicants answer when it suits them, with automatic nudges when they go quiet. |
| 80% of recruiter time goes on unqualified candidates | **Knockout questions first**, automatic disqualification, and a ranked list of qualified candidates with summaries. |
| ~1,000 applications a week, 13 recruiters | Screening needs no recruiter. Recruiters make the final call and book the interview. |
| 45 locations in Spain and Mexico | Spanish (both countries' vocabulary) and English, with code-switching, and GDPR consent. |

In short: *move recruiters from screening to deciding.*

## 2. Core principle: "LLM proposes, code decides"

- A **deterministic state machine** owns the process: what's missing, what comes next, qualified or not. It's the `Screening` aggregate plus the flow's `next_action` (section 3.4).
- The **LLM** handles language: reading messy answers into structured proposals, and writing natural replies. It's an outbound adapter behind a port.
- **Business rules live in the pure-Python domain**, never in the LLM.

The process is auditable, testable, and can't be talked out of a disqualification. The cost is less flexibility than a free-form agent.

### Per-turn loop

```
applicant message
  → [1] Extract (LLM call 1, structured output, no tools)
        proposed answers (with raw quote + confidence), language, intent
        (answer / question / correction / opt-out / abuse / wants a person)
  → [2] Apply (pure Python)
        proposals → value objects → aggregate methods; invalid ⇒ clarify; knockout ⇒ disqualify
  → [3] Next action (flow.next_action)
        AskConsent | Ask | AskPlatforms | Clarify | ConfirmRecap | Close(outcome)
  → [4] Reply (LLM call 2), written from what the code decided
  → save message + state, return reply
```

## 2b. LLM integration with PydanticAI

PydanticAI lives **only inside the LLM outbound adapters**, behind the `MessageExtractor` and `ReplyWriter` ports. Nothing else imports it.

Every turn is **extract → apply → reply**: two model calls, with code deciding in between. The reply depends on things only the code knows (is that date in the past, is Vallecas served, does "no tengo carnet" disqualify), so it can't come from the call that reads the message.

| Feature | Use |
|---|---|
| Extraction agent, `output_type=Extraction` | Returns plain data: proposals, consent, recap confirmation, FAQ question, opt-out, abuse, the message's language. No tools; it can't change anything. |
| Reply agent | Writes the message from the turn's effects and the next action. |
| Dynamic instructions | Built from read-only snapshots. The extractor knows what was just asked (so a bare "sí" is read correctly) and today's date (so "en dos semanas" becomes a date). |
| `output_validator` + `ModelRetry` | Replies must be short, ask one question, be in the right language; proposals must fit their criterion. Failures go back to the model, not to the applicant. |
| Summary agent (`LlmScreeningSummariser`) | Writes the summary the recruiter reads first. |
| A model per agent, `FallbackModel` | Each agent can use its own model; a fallback provider takes over during an outage. |
| `TestModel` / `FunctionModel` | Adapter tests with no API calls. Use-case tests use plain fakes of the ports. |

Changing the model is one setting (`SAZON_LLM_MODEL=anthropic:claude-haiku-5-5`, `openai:…`, `ollama:…`), which is what makes a fair model comparison possible. Tracing (Logfire / OpenTelemetry) isn't wired in yet; PydanticAI supports it natively.

**Rejected: one agent whose tools change the screening.** It saves no calls (the model still needs a second request to reply after its tools run), lets the model choose the order of state changes, and depends on reliable tool calling, which small local models lack.

## 2c. Choosing the LLM

**What matters, in order:** reliable structured output; natural Spanish for Spain and Mexico, and Spanglish; latency (under ~2 s a turn); cost at 1K–10K conversations a week; data protection (GDPR, LFPDPPP); ease of running.

**Cloud, not self-hosted.** A GPU server costs roughly $700–1.5K a month, more than the API at this volume, and laptop-sized local models are weaker at structured output and Spanish. PydanticAI keeps local a one-line switch: if data residency ever requires it, the same evals against `ollama:qwen…` settle whether a local model is good enough. Meanwhile, cloud data protection comes from a processing agreement, zero retention and EU-region hosting.

**Shortlist** (per 1M tokens in / out, checked 2026-12-09): Claude Haiku 5.5 ($0.10 / $0.50), Claude Sonnet 5.5 ($2 / $10), GPT-6.1-terra ($1 / $5), Gemini 3.8 Flash ($0.75 / $3.75, promotional).

**Decided by evals, not opinion.** 23 scripted scenarios (happy paths in both languages, knockouts, vague answers, Spanglish, corrections, questions, injection, abuse, silence) are played by a simulated applicant against the real agent. Each run is scored on recorded fields, the outcome, rule breaks (one question per message, right language), an LLM tone judge, latency and cost. The **cheapest model that meets the bar** wins: **Claude Haiku 5.5** for extraction, replies and summaries, with a fallback model configurable (`SAZON_LLM_FALLBACK_MODEL`).

**Measured:** $0.0018–0.0023 per conversation (about $20 a week at 10K), turns at p50 2.2 s / p95 4.7 s, over 69 conversations. A recruiter phone screen costs several euros, so cost was never the constraint; quality and latency were.

**Using the evals honestly:**
- **Correctness is the bar; tone is a signal.** Outcomes, fields and rule breaks are exact, so a failure is a bug. The tone judge is another LLM and varies run to run.
- **Measure the noise first.** Each scenario runs three times (`--repeat 3`); a fix only counts if it beats the spread.
- **Held-out scenarios** are never used to choose fixes, only to catch regressions.
- **Prefer checks and structure to prompt rules.** A checkable failure goes back to the model with the reason; a flow problem changes the flow; a new prompt sentence is the last resort.
- **Limits:** the applicant is simulated, and rare failures need many runs to see. The recap is the backstop: it shows only recorded values, so the applicant can catch a wrong one.

*A note on bias:* the AI tool used to build this is made by one of the vendors compared. The evals exist partly so the choice rests on measurements.

## 3. Backend architecture: strict hexagonal + DDD

### 3.1 Rules (and how they're enforced)

1. **Dependencies point inward:** adapters → application → domain.
2. **The domain is pure Python:** frozen dataclasses and the standard library, no frameworks. Every business rule lives here.
3. **The application layer** holds the use cases and defines the ports as `typing.Protocol`s. It orchestrates; it decides nothing.
4. **Adapters** implement the ports: inbound (FastAPI, the DBOS scheduler) call in; outbound (SQLModel, PydanticAI, speech, YAML) are called. Frameworks appear only here.
5. **Bounded contexts don't import each other**, except one outbound adapter (section 3.2).
6. **One composition root**, `bootstrap.py`, with manual dependency injection.
7. **`import-linter` enforces all of this in CI**, so a forbidden import fails the build.

### 3.2 Bounded contexts

| Context | Type | Responsibility |
|---|---|---|
| **Screening** | Core | The conversation with an *Applicant*: consent, criteria, knockouts, outcome, nudges, transcript. |
| **Recruitment** | Supporting | The recruiter's *Candidate*: pipeline status, notes, interview. |

Service areas and the FAQ are reference data behind ports. Analytics isn't a context: it has no rules, only counting, so it's query services over Screening's tables (section 3.6).

**Screening hands over to Recruitment through one port.** When a screening qualifies, Screening calls its own `CandidatePipeline.submit(QualifiedApplicant)`. The adapter behind it is the anti-corruption layer: it translates to Recruitment's `CreateCandidate` and calls Recruitment's inbound port, in the same transaction (section 3.5a). Neither domain knows the other.

**No domain events yet.** There's one consumer of "screening completed", and analytics is SQL over stored state. Events and a transactional outbox come together when a second consumer or an async side effect appears (WhatsApp sends, ATS sync); only the `CandidatePipeline` adapter changes.

### 3.3 Ubiquitous language

| Term | Meaning |
|---|---|
| **Applicant** | The person being screened. |
| **Screening** | One screening attempt by one applicant. |
| **Criterion** | Required information: location, name, licence, availability, schedule, experience, start date. |
| **Knockout** | A criterion that can disqualify: location, licence. |
| **Answer** | A validated value with the applicant's own words and a confidence. |
| **Clarification** | A follow-up when an answer was invalid or ambiguous. |
| **Outcome** | Qualified, Disqualified, Abandoned, Escalated or Opted out. |
| **Nudge** | A follow-up when the applicant goes quiet. |
| **Candidate** | A qualified applicant in the recruitment pipeline. |

### 3.4 Tactical design: Screening context

**`Screening` is the only aggregate.** It holds consent, answers, language, country, clarification counts, the outcome (and the stage it happened at), nudges, a `version` for optimistic locking, and the transcript. The transcript lives inside it because answers and messages change together on every turn; a screening is about 30 short messages.

**Invariants:** no answers before consent; nothing changes after an outcome; a failed knockout disqualifies at once; completion needs every criterion *and* a confirmed recap; corrections are allowed until then.

**Value objects:** `FullName`, `DriversLicence`, `Location`, `Availability`, `SchedulePreference`, `DeliveryExperience`, `StartDate`, `Answer`, `Outcome`. Each answer value knows its criterion, so it can't be filed under the wrong one.

**Policies** are pure functions: `flow.next_action` picks the next step, `eligibility.knockout_reason` holds the knockout rules, and `reengagement.decide` says when to nudge and when to give up.

**Not in the domain:** language parsing (the LLM turns "en dos semanas" into a date; the domain checks it's not in the past) and place lookup (the application resolves text to a `Location` through `ServiceAreaDirectory`; the aggregate applies "not served ⇒ disqualified").

### 3.5 Ports (Screening)

| Direction | Port | Implemented by |
|---|---|---|
| Inbound | `StartScreening`, `HandleApplicantMessage`, `HandleSpokenMessage`, `SpeakAgentMessage`, `SendDueNudges`, `EraseApplicantData`, `GetScreeningStats` | FastAPI routes, DBOS scheduler |
| Outbound | `ScreeningRepository`, `UnitOfWork` | SQLModel (+ in-memory fakes) |
| Outbound | `MessageExtractor`, `ReplyWriter`, `ScreeningSummariser` | PydanticAI agents (+ scripted fakes) |
| Outbound | `CandidatePipeline` | Adapter → Recruitment's `CreateCandidate` |
| Outbound | `ServiceAreaDirectory`, `KnowledgeBase`, `MessageTemplates` | YAML files (fixed wording for the greeting and nudges: WhatsApp requires pre-approved templates) |
| Outbound | `ApplicantMessenger` | No-op on the web chat; WhatsApp Business API later |
| Outbound | `SpeechToText`, `TextToSpeech` | Parakeet and Piper on ONNX Runtime; `None` when not installed |
| Outbound | `ScreeningStatsReadModel`, `Clock`, `IdGenerator` | SQL read model, system clock, UUIDs |

**One turn through the layers:**
```
POST /screenings/{id}/messages
  → HandleApplicantMessage
      load Screening; record the message; save        ← the applicant's words are never lost
      extraction = extractor.extract(context)           ← LLM call 1
      apply: proposals → value objects → aggregate      ← the code decides, in memory
      reply = reply_writer.write(context, effects)      ← LLM call 2
      save (if qualified: with the candidate, in one transaction)
```
No transaction is open during either LLM call.

### 3.5a Unit of work: where it's needed and why

Most use cases change one aggregate, and the repository's own transaction is enough. A unit of work is used only where two writes must succeed or fail together:

- **Qualifying:** save the screening *and* create the candidate, or a qualified applicant never reaches recruiters.
- **Erasure (GDPR):** anonymise the screening *and* the candidate, or the person is half erased.

The repositories join an open unit of work instead of committing on their own (sessions are scoped to the asyncio task). Eventual consistency (an outbox) would be the stricter DDD rule, but adds moving parts for a handover that can't be refused; it becomes an event if the contexts ever split into services.

Two other guarantees:
- **Optimistic locking** on `Screening.version`: if two messages race, the second save fails and is retried on fresh state.
- **Idempotent nudges:** one transaction per screening, and a unique `(screening, nudge number)` claimed before sending, so a crash never sends the same reminder twice.

### 3.6 Reads through query services

`Candidate` (Recruitment's aggregate) allows only valid pipeline transitions, and a rejection needs a reason. Commands: `CreateCandidate`, `ShortlistCandidate`, `RejectCandidate`, `AddRecruiterNote`, `ScheduleInterview`.

**Reads skip the aggregates.** Lists with filters and paging, the candidate detail (which joins both contexts) and analytics (`GROUP BY` counts) don't fit `get(id)`/`save()`. So each is a query service (`ListCandidates`, `GetCandidateDetail`, `GetPipelineOverview`, `GetScreeningStats`) reading through a read-model port that returns DTOs, with SQL adapters in `adapters/outbound/read_model/`. Same database, same tables, no projections.

### 3.7 Repository and package layout

A uv workspace (Python) and a pnpm workspace (TypeScript) share one root. They're linked by one generated contract: `pnpm gen:api-types` exports the OpenAPI schema and generates `web/src/api/generated.ts` with Orval, so the frontend can't drift from the API.

```
api/
  data/                       # service_areas.yaml, faq, message templates
  migrations/                 # Alembic
  evals/                      # scenario runner: real models, run on purpose, not in pytest
  src/sazon/
    shared_kernel/            # IDs, Language, Clock: deliberately tiny
    screening/                # core context
      domain/                 # screening, values, criteria, flow, eligibility, reengagement
      application/
        ports/                # inbound.py (use-case protocols), outbound.py
        use_cases/            # one module per use case
        queries/              # query services + read DTOs
        dto.py
      adapters/
        inbound/              # http.py (FastAPI), scheduler.py (DBOS)
        outbound/             # persistence/, read_model/, llm/, speech/, service_areas.py,
                              # knowledge.py, candidate_pipeline.py, message_templates.py, messaging.py
    recruitment/              # supporting context, same shape, smaller
    platform/                 # settings, DB engine and sessions, DBOS: plumbing, not a layer
    bootstrap.py              # composition root (also used by the evals)
    main.py                   # create_app()
  tests/                      # mirrors src; support/ holds in-memory fakes of every port
web/
  src/chat/, src/routes/      # applicant chat
  src/recruiter/              # dashboard
  src/api/generated.ts        # generated client
```

Contexts first, then layers, so each context reads as one unit and could become its own package. `import-linter` (in `api/pyproject.toml`) checks the layers per context, the independence of the two contexts (one allowed crossing: `candidate_pipeline` → Recruitment's inbound port), and that `platform` is imported only by adapters and the composition root.

### 3.8 Trade-offs

- **More code:** mappers between domain, ORM and API shapes, and validation in two places (shape at the edge, rules in the domain). Kept small by two contexts with one aggregate each, manual DI, no event bus, and query services for reads.
- **What we get:** swapping the LLM, channel or database is an adapter change; the domain and use cases are tested in seconds with no LLM or database; the model can't take the process off-script.
- **The risk is over-engineering**, so the rule is strict boundaries, minimal ceremony: no generic base repositories, no command bus.

### 3.9 Stack

- **Backend:** Python 3.14, FastAPI (JSON only), async end to end: a turn mostly waits on two LLM calls.
- **Storage:** SQLModel for table models only (domain objects and API schemas stay separate, joined by mappers), Alembic, SQLite now and Postgres in production.
- **LLM:** PydanticAI, inside the `llm` adapter only (section 2b).
- **Speech:** ONNX Runtime with Parakeet and Piper (section 6). Python 3.14 rather than 3.15 because ONNX Runtime has no 3.15 wheels yet.
- **Frontend:** React 19, Vite, TanStack Query, Tailwind, an Orval-generated client; TypeScript 7, Biome, Vitest. The chat gets each reply in the response to the applicant's message, and polls every 15 s so nudges appear.
- **Checks:** ruff, ty, import-linter, pytest; Biome, tsc, Vitest; all in `pnpm check`.
- **Toolchain** pinned with proto: Python 3.14, Node 26, pnpm 12, uv 0.13.
- **Scheduling: DBOS.** A cron workflow runs `SendDueNudges` every few minutes; the use case asks who is due and `reengagement.decide` decides, so a reply needs nothing cancelled. Schedules and checkpoints live in the database: each tick has a deterministic ID, so it runs once even with several processes, and there's no broker. DBOS is at-least-once, so the nudges stay idempotent anyway (section 3.5a). It runs inside the API process, on the API's event loop; section 7 covers moving it to a worker. Rejected: APScheduler (no durability, runs on every instance), Celery (broker, weak async), Taskiq (broker; right if a general task queue is ever needed).

## 4. Data model

The fields, their validation and which ones disqualify are in [process-design.md §3](process-design.md). Every answer also keeps the applicant's exact words and a confidence, so recruiters can see what was actually said, and the screening keeps language, country, consent, status, drop-off stage and summary.

## 5. Conversation design

The stages, edge cases, outcomes and tone are in [process-design.md](process-design.md). Location is asked first: it rules out more applicants than the licence, and it settles the country. Two decisions shape the code:

**Country and language are separate.** An applicant in Mexico or Spain may want English.
- *Language* follows the applicant: the greeting uses `?lang=` or the browser's language, then Sofía replies in the language they write or speak, and switches when asked. The model only reports what a message is written in and whether it asks for a language; code decides, so "I can start mañana" never flips a Spanish chat to English.
- *Country* picks Sofía's Spanish (carnet / licencia de manejo), her voice, and, until the city is known, the time zone for quiet hours. It's guessed from `?country=`, else the device's time zone, else the browser's region, and the location answer replaces it. Asking "which language?" up front was rejected: it costs everyone a question.

**Tone:** messaging, not email. One or two short sentences, one question per message, warm and informal (*tú*), light emoji at most. The recap is the one longer message: every answer in a single natural sentence.

## 6. Beyond the core screening

1. **Multi-language and code-switching** (section 5).
2. **Tests and evals:** domain and use-case tests with in-memory fakes, adapter tests on SQLite and `TestModel`, scenario evals (section 2c).
3. **Re-engagement and analytics:** nudges in the applicant's quiet hours, then abandoned with the drop-off stage; completion, drop-off, durations and outcomes by city on the dashboard.
4. **Guardrails:** the model can't change state, so an injected instruction can only produce a proposal the code rejects. Abuse goes to a person and opt-out ends the screening. Erasure, asked for in the chat, needs a one-word confirmation checked in code, so a misread message can never delete anything.
5. **Voice** (below).
6. **Design only:** deployment and scaling to 10K a week (section 7).

### Voice: speech in and out, on our own servers

Many riders would rather talk than type. **Speech is only a way in and out:** a voice message is transcribed and goes through `HandleApplicantMessage` like typed text, marked as spoken. `SpeakAgentMessage` reads one of Sofía's own messages aloud, chosen by position, so the endpoint can't be made to say anything else.

**Mishearings are handled where they matter:**
- The extraction prompt is told the message was spoken and which sound-alikes to expect ("Lobo" for Glovo).
- A name from a voice message is spelled back, so the applicant can type a correction ("Spears" for Spiers).
- More than 30 years of experience is checked once, typed or spoken ("fifty" for fifteen).
- The applicant sees the transcript, and the recap shows only what was recorded.

**Why our own servers.** Browser speech recognition varies by browser and may send audio to a third party; a cloud speech API is another processor of personal data. Open models on ONNX Runtime run on the API's CPU, cost nothing per minute and keep the audio with us. A cloud adapter would be one more class behind the same ports.

**Speech to text: NVIDIA Parakeet TDT 0.6B v3** (int8, via `onnx-asr`): Spanish and English with per-message language detection, punctuated output, much faster than Whisper on a CPU. Measured on short answers spoken by synthetic voices:

| Clips | Word error rate | Typical misses |
|---|---|---|
| Spain (6) | 4% | "Lobo" for Glovo |
| Mexico (4) | 9% | "Narbarte" for Narvarte |
| Spanglish (2) | 6% | "licencia" for "license" |
| English (3) | 32% | mostly one robotic voice |

About 55 ms for a 3-second clip. Enough to choose a model, not to promise accuracy: real applicants' recordings (with consent) should join the evals before launch.

**Text to speech: Piper** voices for Spain, Mexico and British English, about 0.2 s for an 8-second message.

**In the chat:** an empty composer shows a mic; tap to record, then send or discard. The browser converts to 16 kHz mono WAV before upload. Replies to voice messages play automatically, every Sofía message has a Listen button, and recording stops playback. Voice is optional: `pnpm models:fetch` downloads the models, and the API offers voice only when it finds them.

**Licences:** the models allow commercial use with attribution, but **`piper-tts` is GPL-3.0**. Fine as a service we run; legal should review it before the code is handed to a client, or swap in a permissive engine behind the same port.

**At scale:** models load once at startup, inference runs in worker threads in parallel, and 10K conversations a week is a few seconds of CPU a minute. Beyond that, speech becomes its own service. On WhatsApp, voice notes (Ogg/Opus) are converted to WAV and go through the same use case.

## 7. Scaling (10K a week ≈ one conversation a minute)

**Volume isn't the problem.** 10K conversations of about 12 turns is roughly 25 turns a minute in the daytime; each waits ~3 s on the LLM, so only a handful run at once. What changes is reliability: no lost or duplicated messages across crashes, deploys and retries.

**Several instances → Postgres.** SQLite is one file on one machine. Postgres is a URL change for both the app and DBOS.

**WhatsApp → DBOS workflows.** The webhook must answer fast, but a turn takes seconds. So the webhook saves the message, starts a DBOS workflow and returns 200. The workflow runs the turn in the background, with the LLM calls and the send as steps, so a crash resumes from the last finished step.
- **No duplicates:** the WhatsApp message ID is the workflow ID, so a redelivered webhook doesn't run twice.
- **One turn at a time per conversation:** a DBOS queue keyed by screening (to confirm in the DBOS version used). Optimistic locking already stops two turns overwriting each other.

**DBOS is one option, not the only one** (Temporal, or a broker with Celery or Taskiq, would work too). We already use it for nudges, it needs no extra infrastructure, and it scales as far as Postgres does, far beyond 10K a week.

**Workers only when needed.** Workflows start in the API process, as the nudge sweep does. A separate worker (same image, listening to the queue, serving no HTTP) comes in if voice CPU or isolation calls for it. Deploy both together: DBOS recovers a workflow only on the version that started it.

**Limits to watch:** LLM rate limits (~4 requests a second at peak), voice CPU, and WhatsApp's 24-hour window (later nudges must be pre-approved templates, which ours already are).

**Not built yet:** cost tracking in production, per-turn tracing, and the evals as a CI gate.
