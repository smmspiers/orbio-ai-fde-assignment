# Approach & Architecture — Grupo Sazón Screening Agent

Working notes for planning. They are not a deliverable, but they feed the Phase 1 doc and the README.

## 1. The real problem (start the presentation here)

| Client pain | What the solution has to do |
|---|---|
| 60% of candidates don't answer calls | Go **async and messaging-first** (WhatsApp-style chat). Candidates answer when it suits them, and silence triggers automatic follow-ups. |
| 80% of recruiter time goes to unqualified candidates | **Ask knockout questions first** and disqualify automatically. Recruiters only see a ranked list of qualified candidates, each with a summary. |
| ~1000 applications/week, 13 recruiters | Screening needs no recruiter involvement. Recruiters only make the final call. Bonus: let the agent book the interview. |
| 45 locations in Spain and Mexico | ES/EN with code-switching, regional vocabulary (e.g. "CDMX" vs. "Ciudad de México"), and GDPR consent for Spain. |

The pitch: *move recruiters from screening to deciding.*

## 2. Core architecture principle: "LLM proposes, code decides"

Don't let a free-form LLM run the whole conversation. Use a **hybrid**:

- A **deterministic state machine** owns the process: which fields are still missing, which stage comes next, and whether the candidate is qualified or disqualified. In DDD terms it is the `Screening` aggregate plus the `ScreeningFlow` policy (section 3.4).
- The **LLM** handles the language: understanding messy answers, pulling out structured fields, and writing natural replies in the right tone and language. It is just an outbound adapter behind a port.
- **Business rules live in the pure-Python domain.** The edges check only the shape of the data (Pydantic in the adapters). Business rules are never left to the LLM.

Why: the process is auditable and testable, it can't be talked out of a disqualification, and its behaviour is predictable for the client. The cost is less flexibility than a pure agent. That trade-off is worth explaining in the presentation.

### Per-turn loop

```
inbound message
   │
   ▼
[1] Extraction (LLM call 1, structured output, no tools)
     input: persona + stage + missing fields + history + candidate msg
     output: proposed field updates (+ confidence, raw quote), detected language,
             intent (answer / question / correction / off-topic / abuse / opt-out),
             sentiment
   │
   ▼
[2] Validator (pure Python)
     normalize → validate each field → apply rules (no license ⇒ DQ, out-of-area ⇒ DQ)
     invalid/ambiguous ⇒ mark for clarification
   │
   ▼
[3] State machine → next action
     ASK(field) | CLARIFY(field, reason) | ANSWER_FAQ | CONFIRM_SUMMARY
     | DISQUALIFY(reason) | COMPLETE | ESCALATE_TO_HUMAN
   │
   ▼
[4] Response generator (LLM): turns the action into a short chat message
     in the candidate's language (LLM call 2). Always a separate call: the reply
     can't be written until steps 2–3 have decided what happened.
   │
   ▼
persist message + state + events → reply
```

## 2b. LLM integration with PydanticAI

PydanticAI lives **only inside the LLM outbound adapters**, which implement the `MessageExtractor` and `ReplyWriter` ports (section 3.5). The rest of the system never imports it.

**Every turn is extract → apply → reply: two model calls, with the code deciding in between.** The reply depends on things only the code knows: is that date in the past, is Vallecas a place we serve, does "no tengo carnet" disqualify, what comes next. So it can't be written by the same call that reads the applicant's message.

| PydanticAI feature | How it's used here |
|---|---|
| `extraction_agent`, `output_type=Extraction` | Implements `MessageExtractor`. Reads the applicant's message and returns plain data: proposed answers (each with the raw quote and a confidence), consent, recap confirmation, a question for the FAQ, a request for a human, opt-out, abuse, and the message's language. It has no tools and can't change anything. |
| The use case, between the calls | **Apply**: turns proposals into value objects and calls the `Screening` aggregate's methods, in an order the code chooses. The aggregate enforces the rules; `ScreeningFlow` decides what's next. |
| `reply_agent`, `output_type=AgentReply` | Implements `ReplyWriter`. Writes the message from what the code decided: the effects of this turn (accepted, needs clarification, disqualified…), the next action, any FAQ answer, and the language. |
| `@agent.instructions` (dynamic) | Built from `ExtractionContext` and `ReplyContext`, read-only snapshots from the application layer. The extractor is told what was just asked, so a bare "sí" means consent or confirmation as appropriate, and today's date, so "en dos semanas" becomes a date. |
| `@agent.output_validator` + `ModelRetry` | Checks on the reply: short enough for a chat message, one question, the right language. Checks on the extraction: each proposal has the right shape for its criterion. A failure goes back to the model to retry instead of reaching the candidate. |
| A separate small `summary_agent` with `output_type=CandidateSummary` | Writes the post-conversation summary and recruiter notes. |
| The transcript as context | Both agents get the recent messages in their instructions. No PydanticAI message history is stored: the transcript is the only record of the conversation. |
| A model per agent | Extraction is a structured-output task and may run on a smaller, cheaper model than the reply, which carries the tone. The evals decide (section 2c). |
| `TestModel` / `FunctionModel` | Integration tests for the adapters run with no API calls. The application tests use hand-written fakes of the two ports and don't touch PydanticAI at all. The scenario evals use the real models. |
| `FallbackModel` | Primary model → backup provider when an API outage happens. |
| Logfire / OpenTelemetry instrumentation | Traces every turn: both calls, with tokens and latency. Good to show in the demo. |

**Changing the model is a one-line config change** (for example `LLM_MODEL=anthropic:claude-haiku-5-5`, `openai:…`, `google:…` or `ollama:…`). That is how we can compare models fairly in the evals (section 2c).

**Considered and rejected: one agent whose tools change the screening.** It doesn't save a call: the model needs one request to call its tools and another to write the reply after seeing their results. But the adapter would then call back into the application mid-turn, the model would choose the order of state changes, and it depends on reliable tool calling, which small local models lack. Extract → apply → reply keeps every state change in our code, in an order our code chooses.

## 2c. Choosing the LLM

### What matters for this client (in priority order)
1. **Reliable structured output.** Every turn depends on the extraction being right.
2. **Spanish quality**, both Spain and Mexican Spanish, plus Spanglish code-switching. Natural chat tone, not a translation feel.
3. **Latency.** It's a chat now and possibly voice later, so aim for under ~2 seconds per turn across both calls. The extraction's output is small, so most of the time goes on the reply.
4. **Cost per conversation at 1K–10K conversations a week.**
5. **Data protection.** Candidate PII from Spain falls under GDPR (EU data residency, retention) and from Mexico under LFPDPPP.
6. **Ease of running.** Reviewers need to run the repo, and Orbio needs to operate it.

### Cloud vs. local

| | Cloud API (Claude / OpenAI / Gemini) | Local / self-hosted (Qwen, Mistral, Gemma via Ollama or vLLM) |
|---|---|---|
| Structured output and Spanish quality | Best available | Good on large models, noticeably weaker at sizes that run on a laptop |
| Latency | ~1–2 s, nothing to manage | Fast on a good GPU, slow on a laptop CPU |
| Cost | Pay per token, nothing up front | A GPU server costs roughly $700–1.5K/month running all the time, plus engineering time to operate it |
| Data privacy | Personal data leaves our systems. Mitigate with a data processing agreement, zero-retention options, EU-region hosting (Bedrock/Vertex EU regions; confirm what's available) | Data never leaves. This is the strongest selling point for local. |
| Running the demo and reviewer setup | Just an API key | Several-GB model download and GPU-dependent performance |
| Scaling to 10K/week | Nothing to do | Capacity planning, autoscaling GPUs |

**Decision: cloud for the build and for production, with local kept as a supported, tested option.** At this volume a self-hosted GPU costs more than the API would (see below) and the quality is lower. Because PydanticAI makes local a one-line switch, we can run the same evals against `ollama:qwen…` and show the results. That answers the inevitable "what about data privacy / on-prem?" question with data rather than an opinion.

### Shortlist (prices per 1M tokens, input / output, checked 2026-12-09)

| Model | Price | Role |
|---|---|---|
| Claude Haiku 5.5 | $0.10 / $0.50 | **Main candidate.** Cheapest and fast. |
| Claude Sonnet 5.5 | $2 / $10 (cache reads $0.10) | Quality baseline, and the backup for hard cases |
| GPT-6.1-terra | $1 / $5 | Cross-provider comparison |
| GPT-6.1-sol | $2 / $10 | Cross-provider comparison |
| Gemini 3.8 Flash | $0.75 / $3.75 (promotional; $1.50 / $7.50 from 2027-01-01) | Cross-provider comparison |
| Qwen (mid-size, via Ollama) | Hardware cost only | Local/privacy option |

### Rough cost per conversation
Assumptions: ~12 turns per conversation, each making two calls (extract, then reply); ~2K tokens of instructions per call (cached); the recent transcript as context (~30K input tokens not cached in total); ~5K output tokens; plus one summary call.
- Sonnet 5.5: about **$0.12** per conversation, so ~$120/week at 1K and ~$1,200/week at 10K.
- Haiku 5.5: about **$0.007** per conversation, so ~$70/week at 10K.
- For context: one recruiter phone screen costs several euros of recruiter time, so either model is negligible. That frees the choice to be about quality and latency first.

These numbers are estimates. The eval harness will log real token usage per conversation and replace them.

### How the choice is made: an eval, not opinion
1. Build ~20–30 scripted candidate scenarios: happy path in ES and EN, no license, outside the area, vague answers, Spanglish, corrections, off-topic questions, prompt injection, abuse, going silent.
2. A simulated candidate (an LLM playing the persona) talks to the agent running each shortlisted model.
3. Score each model on:
   - field extraction accuracy against the expected JSON
   - correct pass/disqualify decision
   - turns taken to finish
   - rule-breaking (more than one question per message, wrong language)
   - an LLM judge for tone
   - p50/p95 latency
   - cost
4. Choose the **cheapest model that meets the quality bar**. Expected result: Haiku 5.5 for conversation turns and summaries, with Sonnet 5.5 as backup or used when a conversation gets complicated (repeated clarifications, frustrated candidate). The model comparison table becomes a slide in the presentation.

*Honesty note for the presentation:* the AI tool used to build this is made by one of the vendors being compared. The eval exists partly so the model choice rests on measured results.

## 3. Backend architecture: strict hexagonal + DDD

### 3.1 Rules (and how they're enforced)

1. **Dependencies point inward only:** adapters → application → domain. Nothing in an inner layer imports from an outer one.
2. **The domain is pure Python.** Frozen dataclasses and the standard library only. No Pydantic, PydanticAI, FastAPI or SQLAlchemy imports. All business rules live here: what disqualifies, which stage comes next, what counts as a valid answer.
3. **The application layer** holds the use cases and defines the **ports** as `typing.Protocol`s:
   - *inbound (driving) ports*: the use-case interfaces
   - *outbound (driven) ports*: repositories, unit of work, the LLM agent, the service-area directory, the knowledge base, the event bus and the clock

   It orchestrates; it makes no business decisions itself.
4. **Adapters** implement the ports. FastAPI, the scheduler and the voice webhook drive the application. SQLAlchemy, PydanticAI, the YAML files and the event bus are driven by it. Frameworks appear only here.
5. **Bounded contexts don't import each other.** They communicate only through integration events in a shared `contracts` package.
6. **One composition root** (`bootstrap.py`) wires the adapters into the use cases with manual dependency injection: explicit, and no container magic.
7. **The rules are checked in CI by `import-linter`.** There are layer contracts per context and independence contracts between contexts, so a forbidden import fails the build rather than relying on discipline.

### 3.2 Strategic design: subdomains and bounded contexts

| Bounded context | Subdomain type | Responsibility |
|---|---|---|
| **Screening** | **Core**: this is the product | Running a screening conversation with an *Applicant*: consent, criteria, knockouts, outcome, nudges, the transcript. |
| **Recruitment** | Supporting | The recruiter's view of a *Candidate* after screening: pipeline status (new → shortlisted → interview → hired/rejected), notes, decisions. |
| **Analytics** | Supporting (read side only) | Projections built from events: completion rate, drop-off by stage, durations, outcomes by city. It has no aggregates; it is CQRS read models. |
| Service areas, FAQ knowledge | Generic | Reference data, accessed through ports. They don't get their own context. |

The **same person is modelled differently in each context**, which is the point of having separate contexts:
- In Screening they are an `Applicant` whose answers are still being collected and validated.
- In Recruitment they are a `Candidate` with a pipeline status and recruiter notes.

Recruitment only ever sees the published `ScreeningCompleted` integration event. It never sees Screening's internal model.

**Context map:** Screening publishes events (Screening is upstream, using a published language). Recruitment and Analytics consume them, each through its own translation layer (anti-corruption layer). For now an in-process event bus carries them. In production that becomes a transactional outbox feeding a queue, with no change to either domain.

### 3.3 Ubiquitous language (used in code, docs and the UI)

| Term | Meaning |
|---|---|
| **Applicant** | The person being screened. |
| **Screening** | One screening attempt by one applicant. |
| **Criterion** | A required piece of information: name, licence, location, availability, schedule, experience, start date. |
| **Knockout criterion** | A criterion that can disqualify: licence, location. |
| **Answer** | A validated value for a criterion, together with the candidate's exact words (raw quote) and a confidence level. |
| **Clarification** | A follow-up question asked when an answer was invalid or ambiguous. |
| **Outcome** | Qualified, Disqualified (with reason), Abandoned, Escalated, or Opted out. |
| **Nudge** | A follow-up message sent when the applicant goes quiet. |
| **Service area** | A covered country/city/zone. |
| **Candidate** | A screened applicant in the recruitment pipeline. |
| **Recruiter** | A Grupo Sazón user who makes the final decision. |

### 3.4 Tactical design: Screening context

**Aggregates**
- **`Screening`** (aggregate root). Holds the consent, the answers by criterion, the stage, the language, clarification counts, the outcome and the timestamps. It enforces these invariants:
  - No answers can be recorded before consent is given.
  - No changes are allowed once there is an outcome.
  - A failed knockout criterion immediately sets the outcome to Disqualified and raises `ApplicantDisqualified`.
  - The screening can only complete when every criterion is answered *and* the applicant has confirmed the recap.
  - Corrections are allowed until confirmation; correcting a knockout answer to a failing value disqualifies.
  - After N clarifications on the same criterion, the answer is accepted with low confidence or the screening is escalated.
- **`Conversation`** (a separate aggregate, linked by `ScreeningId`). An append-only transcript of messages, which is also the LLM's conversation context. It's separate so the transcript, which keeps growing, doesn't bloat the Screening aggregate or its transactions.

**Value objects:** `FullName`, `LicenceStatus`, `Location(country, city, zone)`, `Availability` (a set), `SchedulePreference` (a set), `DeliveryExperience(years, platforms)`, `StartDate`, `Language`, `Consent`, `Answer[T](value, raw_quote, confidence)`, `Outcome`, `DisqualificationReason`.

**Domain services and policies** (pure functions):
- **`ScreeningFlow`** decides the next action from the aggregate's state: `Ask(criterion)`, `Clarify(criterion, reason)`, `ConfirmRecap`, `Close(outcome)` or `Escalate`. **This is the state machine from section 2.**
- **`EligibilityPolicy`** holds the knockout rules.
- **`ReengagementPolicy`** decides, given the time since the last message and the nudges already sent, whether to nudge, how many times, and when to mark the screening abandoned.

**Domain events:** `ScreeningStarted`, `ConsentGiven`, `AnswerRecorded`, `AnswerRejected`, `ApplicantDisqualified`, `ScreeningCompleted`, `ScreeningAbandoned`, `EscalationRequested`, `ApplicantOptedOut`, `NudgeSent`. Aggregates collect them, and the unit of work publishes them **after commit**.

**What the domain does *not* do:**
- **Natural-language parsing.** The LLM adapter turns "en dos semanas" into a proposed ISO date with the raw quote attached. The domain only validates the result (not in the past, within the hiring horizon), using `Clock`.
- **Looking up the service area.** The application layer resolves the text to a `Location` through the `ServiceAreaDirectory` port and passes the coverage result into the aggregate. The aggregate then applies the rule "not covered ⇒ disqualified".

### 3.5 Ports (Screening)

| Direction | Port | Implemented by |
|---|---|---|
| Inbound | `StartScreening`, `HandleApplicantMessage`, `SendDueNudges`, `GetScreening` (query), `EraseApplicantData` | FastAPI routes, scheduler job, voice webhook |
| Outbound | `ScreeningRepository`, `ConversationRepository`, `UnitOfWork` | SQLAlchemy adapter (+ in-memory fakes for tests) |
| Outbound | **`MessageExtractor`**: `extract(ExtractionContext) -> Extraction` | PydanticAI extraction agent (+ a scripted fake for tests) |
| Outbound | **`ReplyWriter`**: `write(ReplyContext) -> str` | PydanticAI reply agent (+ a fake for tests) |
| Outbound | `ScreeningSummariser`: `summarise(screening, transcript) -> Summary` | PydanticAI adapter |
| Outbound | `ServiceAreaDirectory`, `KnowledgeBase` | YAML / FAQ-file adapters (later a vector store for RAG) |
| Outbound | `EventPublisher`, `Clock`, `IdGenerator` | In-process bus, system clock, UUID generator |

**How the LLM fits in without breaking the hexagon:**
- The two LLM adapters are ordinary outbound adapters: they take a read-only context and return data. They have no database access, no business rules and no way to change state.
- **Apply** happens in the use case. It turns each proposal into a value object (resolving places through `ServiceAreaDirectory`) and calls the aggregate's methods in an order the code chooses: abuse and opt-out first, then consent, then answers in asking order, then the recap. A proposal that can't become a valid value becomes a clarification.
- Every state change goes through aggregate methods, so the invariants hold whatever the model extracts.
- The reply is written after the apply step, so it always reflects what the code decided.

**One turn through the layers:**
```
HTTP POST /screenings/{id}/messages          (inbound adapter: DTO → command)
  → HandleApplicantMessage.execute(cmd)      (application)
      uow: load Screening + Conversation
      conversation.append(inbound message)
      extraction = extractor.extract(ExtractionContext.of(screening, conversation))   ← LLM call 1: read
      apply: proposals → value objects → Screening aggregate methods (invariants, events)
      reply = reply_writer.write(ReplyContext.of(screening, effects, ScreeningFlow.next_action(screening)))
                                                                                  ← LLM call 2: write
      conversation.append(reply)
      uow.commit() → publish events
  → ScreeningCompleted → Recruitment ACL → CreateCandidate;  Analytics projector updates
  ← ReplyDTO                                  (inbound adapter: result → JSON)
```

### 3.6 Recruitment and Analytics (kept deliberately thin)

- **Recruitment.** A `Candidate` aggregate with these invariants: valid pipeline transitions only, and a rejection needs a reason. Commands: `ShortlistCandidate`, `RejectCandidate`, `AddRecruiterNote`, `ScheduleInterview` (bonus). An event handler, `OnScreeningCompleted`, creates the Candidate through the translation layer.
- **Reads use CQRS.** The dashboard's list, filter and detail views go through **query ports** that return read DTOs straight from SQL, not through aggregates. Aggregates exist to protect invariants on writes, and loading them just to render a table is wasted work.
- **Analytics.** Only projections and query ports, nothing else.

### 3.7 Package layout

```
backend/
  pyproject.toml                 # incl. [tool.importlinter] contracts
  src/sazon/
    shared_kernel/               # EntityId, AggregateRoot, DomainEvent, Language, Clock protocol
    contracts/                   # integration events (published language between contexts)
    screening/
      domain/
        model/                   # screening.py, conversation.py, value_objects.py, criteria.py
        policies/                # flow.py, eligibility.py, reengagement.py
        events.py  errors.py
      application/
        ports/                   # inbound.py, outbound.py (Protocols)
        use_cases/               # start_screening.py, handle_applicant_message.py, send_due_nudges.py, ...
        dto.py                   # commands, ExtractionContext, Extraction, ReplyContext, read DTOs
      adapters/
        inbound/
          http/                  # FastAPI routers + Pydantic request/response schemas
          cli/                   # terminal chat for fast iteration
          scheduler/             # APScheduler job → SendDueNudges
          voice/                 # bonus
        outbound/
          persistence/           # SQLAlchemy tables, mappers, repositories, UoW
          llm/                   # PydanticAI extraction + reply agents, prompts (ES/EN), model config, summariser
          service_areas/         # YAML directory (+ aliases, fuzzy matching)
          knowledge/             # FAQ knowledge base
    recruitment/  (domain / application / adapters, same shape)
    analytics/    (application / adapters: projections + queries)
    bootstrap.py                 # composition root: wires adapters → use cases
    main.py                      # FastAPI app factory (mounts each context's routers)
  config/
    service_areas.yaml
    faq.md
  tests/
    unit/domain/                 # pure, no mocks needed
    unit/application/            # in-memory repos + fake extractor and reply writer
    integration/adapters/        # SQLite repos; PydanticAI adapter with TestModel/FunctionModel
    contract/                    # same test suite run against fake and real adapters of a port
    evals/                       # simulated-candidate scenarios against the real models
web/                             # React + TS (Vite) — outside the hexagon; talks only to the HTTP API
  src/api/types.ts               # generated from FastAPI's OpenAPI schema
```

### 3.8 Trade-offs (to raise in the presentation)

- **More code.** There are mapping layers between domain ↔ ORM and domain ↔ API DTOs, and duplicated shapes. Mitigations:
  - only two real contexts, plus a read-only analytics side
  - manual dependency injection
  - an in-process event bus
  - a CQRS read side, so queries skip the mapping
- **Pydantic is kept out of the domain.** The domain is fully independent of frameworks, at the cost of writing validation twice: once at the edge (shape) and once in the domain (business rules). That's deliberate: shape checks vs. invariants.
- **What we get back:**
  - Swapping the LLM, the channel (web / WhatsApp / voice) or the database is an adapter change.
  - The domain and use cases are tested quickly with no LLM or database.
  - The "LLM is only an adapter" story directly answers "how do you stop the AI going off-script?".
- **What I'd watch:** over-engineering for an assignment of this size. The rule is "strict boundaries, minimal ceremony": no generic repository base classes, no command bus framework.

### 3.9 Stack
- **Backend: Python + FastAPI.** A JSON API only (no server-rendered HTML). It serves the chat endpoints, the recruiter endpoints and the channel webhooks.
- **Frontend: React + TypeScript (Vite).** One app with two areas:
  - `/apply/:id`: a mobile-first candidate chat that looks like WhatsApp. It streams replies over SSE or WebSocket.
  - `/recruiter`: the dashboard. Candidate table with filters, a detail view (summary, extracted fields, transcript), actions (advance, reject, notes) and an analytics page.
  - TanStack Query for data fetching, and Tailwind + shadcn/ui so it looks finished without spending long on design.
  - **TypeScript types are generated from FastAPI's OpenAPI schema** (`openapi-typescript`). The HTTP adapter's Pydantic schemas are then the single source of truth for the API contract, and the frontend can't drift from the backend.
- **Storage: SQLAlchemy 2.0 + Alembic** in the persistence adapter, on SQLite now and Postgres later. The ORM tables and the domain objects are kept separate, joined by explicit mappers. There's a table per aggregate, an `events` table (which feeds analytics and becomes the outbox later), and read-model tables or views for the dashboard. The extracted answers are also stored as JSON.
- **LLM layer: PydanticAI**, used only inside the `llm` outbound adapter. See section 2b.
- **Architecture checks: `import-linter`** in CI. Also `mypy --strict`, `ruff` and `pytest`.
- **Scheduler: APScheduler** (or a simple polling loop) for re-engagement.

## 4. Data model (screening fields)

| Field | Type / normalized form | Validation | Outcome |
|---|---|---|---|
| full_name | str | Required; at least 2 tokens. Don't block on weird names; confirm instead. | — |
| has_license | bool | Must be clearly yes/no. "Getting it next month" counts as ambiguous: clarify, then DQ with a "come back when you have it" message. | **No ⇒ DQ** |
| city / zone | `{country, city, zone}` | Must match `service_areas.yaml` (aliases + fuzzy match + LLM normalisation). | **Outside the area ⇒ DQ** (offer a waitlist) |
| availability | enum[] {full_time, part_time, weekends} | Must map to the enum. Multiple values allowed. | — |
| preferred_schedule | enum[] {morning, afternoon, evening, flexible} | Must map to the enum. | — |
| experience | `{years: float, platforms: [str]}` | years ≥ 0; "none" is valid (0 years). Normalise platform names (Glovo, Uber Eats, Rappi, DiDi Food, Just Eat…). | — |
| start_date | ISO date + raw text | Parse relative dates ("next Monday", "en dos semanas") against today; must not be in the past. | — |
| *(meta)* language, consent, sentiment, status, drop_off_stage, summary | | | |

Each field keeps its `raw_answer` and a `confidence` so recruiters can see what the candidate actually said.

## 5. Conversation stages (Phase 1 doc outline)

1. **Greeting + consent.** Introduce the agent, the role, roughly how long screening takes (~3 min), and ask for data-processing consent (GDPR). No consent ⇒ end politely.
2. **Name.**
3. **Driver's license** ← knockout question
4. **City / zone** ← knockout question
5. **Availability → schedule**
6. **Experience**
7. **Start date**
8. **Confirm.** Show a short recap: "Is this right?" The candidate can correct any field.
9. **Outcome**
   - *Qualified*: thank them, explain next steps, (bonus) offer interview slots, notify the recruiter dashboard.
   - *Disqualified*: kind, specific reason, waitlist offer where relevant; nothing goes to the recruiter queue.
   - *Escalate*: abuse, repeated confusion, or the candidate asks for a human ⇒ flag for a recruiter.

Knockout questions come first so neither side wastes time. The candidate can answer several fields in one message, and the state machine skips anything already filled.

**Edge cases to cover in the doc and the evals:** stops responding (nudges at ~2h and ~24h, then abandoned at ~72h with the drop-off stage recorded); ambiguous answers (one clarification, then a best guess flagged low-confidence); switching language mid-conversation (always reply in the language of the latest message); correcting an earlier answer; asking questions (pay, vehicle, hours: answer from the FAQ, then return to the flow); off-topic or prompt-injection attempts; abusive input; opting out or asking to delete data; very short "yes/ok" answers; multiple fields in one message.

**Tone:** messaging, not email. 1–2 short sentences, one question per message, warm and informal (*tú* in both Spain and Mexico), light emoji at most.

## 6. Bonus features — choose for depth (only 10% of the grade)

Recommended order, by value to the client and how well each fits the architecture:
1. **Multi-language + code-switching.** Nearly free with this design, and essential for the client.
2. **Tests + evals.** Unit tests for the validators and state machine, plus a scenario simulator in which an LLM plays personas (no license, out of area, goes silent, Spanglish, troll). This also strengthens the 40% technical score.
3. **Re-engagement + analytics.** Directly targets the "60% don't answer" problem. Show completion rate, drop-off by stage and average duration on the dashboard.
4. **Guardrails.** Mostly covered by the "code decides" design. Add injection and abuse handling plus PII notes.
5. **Voice (the "Great" tier).** Do this last. A channel-agnostic core means voice is mostly adapter work, using ElevenLabs Conversational AI with a custom LLM pointed at our endpoint, or browser speech-to-text and text-to-speech.
6. *Design-only (cheap, good for the presentation):* ATS API spec, deployment and scaling to 10K/week.

## 7. Scaling story (10K/week ≈ 1 conversation/min on average, with bursts)

Stateless API workers behind a queue, Postgres, WhatsApp Business API webhooks, prompt caching, a small model for the cheap steps, per-conversation cost tracking, and observability (traces per turn, eval regression in CI).

## 8. Build order

1. Phase 1 doc (1–2 pages) — from section 5.
2. Skeleton + `import-linter` contracts, then the Screening domain (aggregates, value objects, `ScreeningFlow`, policies, events) with unit tests. No frameworks yet.
3. Application layer: ports, use cases (including the apply step), tested with in-memory adapters and fakes of the LLM ports.
4. LLM adapters (PydanticAI extraction and reply agents, instructions, output validators).
5. Eval harness + first model comparison, then lock in the LLM choice.
6. Persistence adapter (SQLAlchemy + Alembic) + summariser + Recruitment context + analytics projections.
7. HTTP inbound adapter (FastAPI) → React candidate chat + recruiter dashboard.
8. Bonus features: language → re-engagement (scheduler adapter) → voice (another inbound adapter).
9. README, sample conversations (exported from evals), demo video.
