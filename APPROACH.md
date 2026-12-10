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
persist message + state → reply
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

### Using the eval without fooling ourselves
- **Correctness is the bar; tone is a signal.** The outcome, the recorded fields and the rule-break checks are exact, so a failure there is a bug. The tone judge is another LLM: one run of the same conversation can score 2 and the next 4. Its scores show trends across many runs, and its comments point at things to read, but on its own it isn't a reason to change the agent.
- **Measure the noise before claiming a fix.** Run each scenario several times (`--repeat 3`). A change counts as better only if it beats the spread between repeats. A single run over ~20 conversations proves little.
- **Held-out scenarios.** The scenarios tagged `held-out` are never used to decide what to fix. They only check for regressions, so they show whether a fix generalises or just fits the scenario that prompted it.
- **Prefer checks and structure over prompt rules.** When a failure can be checked (length, a list in the recap, the wrong language's punctuation), the reply goes back to the model with the reason. When it's about the flow (two questions in one), the flow changes. A new sentence in the prompt is the last resort, because long rule lists conflict and get followed less reliably.
- **Known limits.** The applicant is simulated, so real applicants will be messier. Rare failures (about 1 in 15 runs) need many runs to see, and the recap is the backstop for extraction misses: it shows only the recorded values, so the applicant can catch a wrong one before it reaches a recruiter.

*Honesty note for the presentation:* the AI tool used to build this is made by one of the vendors being compared. The eval exists partly so the model choice rests on measured results.

## 3. Backend architecture: strict hexagonal + DDD

### 3.1 Rules (and how they're enforced)

1. **Dependencies point inward only:** adapters → application → domain. Nothing in an inner layer imports from an outer one.
2. **The domain is pure Python.** Frozen dataclasses and the standard library only. No Pydantic, PydanticAI, FastAPI or SQLModel imports. All business rules live here: what disqualifies, which stage comes next, what counts as a valid answer.
3. **The application layer** holds the use cases and defines the **ports** as `typing.Protocol`s:
   - *inbound ports*: the use-case interfaces
   - *outbound ports*: repositories, unit of work, read models (behind the query services), the LLM agent, the service-area directory, the knowledge base, the candidate pipeline and the clock

   It orchestrates; it makes no business decisions itself.
4. **Adapters** implement the ports. Inbound adapters (FastAPI, the scheduler, the voice webhook) call into the application. Outbound adapters (SQLModel, PydanticAI, the YAML files) are called by it. Frameworks appear only here.
5. **Bounded contexts don't import each other's domain or application internals.** The only permitted crossing is one outbound adapter: Screening's `CandidatePipeline` adapter calls Recruitment's inbound port (section 3.2).
6. **One composition root** (`bootstrap.py`) wires the adapters into the use cases with manual dependency injection: explicit, and no container magic.
7. **The rules are checked in CI by `import-linter`.** There are layer contracts per context and independence contracts between contexts, so a forbidden import fails the build rather than relying on discipline.

### 3.2 Strategic design: subdomains and bounded contexts

| Bounded context | Subdomain type | Responsibility |
|---|---|---|
| **Screening** | **Core**: this is the product | Running a screening conversation with an *Applicant*: consent, criteria, knockouts, outcome, nudges, the transcript. |
| **Recruitment** | Supporting | The recruiter's view of a *Candidate* after screening: pipeline status (new → shortlisted → interview → hired/rejected), notes, decisions. |
| Service areas, FAQ knowledge | Generic | Reference data, accessed through ports. They don't get their own context. |

Analytics (completion rate, drop-off by stage, durations, outcomes by city) is **not** a bounded context. It has no behaviour and no invariants, only counting. It is a few query services over the Screening tables (section 3.6).

The **same person is modelled differently in each context**, which is the point of having separate contexts:
- In Screening they are an `Applicant` whose answers are still being collected and validated.
- In Recruitment they are a `Candidate` with a pipeline status and recruiter notes.

**Context map (no events, no bus):**
- Screening is upstream of Recruitment. When a screening ends with the outcome Qualified, Screening calls its own outbound port, `CandidatePipeline.submit(QualifiedApplicant)`.
- The adapter behind that port is the translation layer (anti-corruption layer). It turns Screening's `QualifiedApplicant` DTO into Recruitment's `CreateCandidate` command and calls Recruitment's inbound port.
- The call is synchronous and runs in the same transaction (section 3.5a), so a qualified applicant is never lost between the two contexts.
- Neither domain knows about the other. Only that one adapter crosses the boundary, and `import-linter` enforces that.

**Why no domain events or event bus yet.** There is exactly one consumer of "screening completed" (Recruitment). Analytics can be answered with SQL over state we already store. An event bus now would add publish-after-commit plumbing, handler wiring and asynchronous failure modes for no benefit.

**When to add them:** when a second consumer appears, or when a side effect has to run asynchronously with retries (sending outbound WhatsApp messages, syncing with an ATS, notifying recruiters). At that point domain events and a transactional outbox go in together. Only the `CandidatePipeline` adapter changes (call directly → publish to the outbox); both domains stay as they are. That's a good answer to "how does this scale?".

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

**Aggregate: `Screening`** (the only aggregate in this context). It holds:
- the consent, the answers by criterion, the stage, the language and the clarification counts
- the outcome (with the stage at which it happened, which gives us the drop-off stage)
- the nudges sent and the timestamps
- a `version` used for optimistic locking
- **the transcript**: an append-only list of `Message` entities, which is also the LLM's conversation context

It enforces these invariants:
- No answers can be recorded before consent is given.
- No changes are allowed once there is an outcome.
- A failed knockout criterion immediately sets the outcome to Disqualified.
- The screening can only complete when every criterion is answered *and* the applicant has confirmed the recap.
- Corrections are allowed until confirmation; correcting a knockout answer to a failing value disqualifies.
- After N clarifications on the same criterion, the answer is accepted with low confidence or the screening is escalated.

**Why the transcript is inside `Screening` rather than its own aggregate.** The answers and the messages change together on every turn, and a screening's lifecycle ends that conversation. Two things that are always changed together, under the same rules, are one aggregate. Size isn't a concern: a screening is about 30 short messages.

**Value objects:** `FullName`, `DriversLicence`, `Location(city, served, country, zone)`, `Availability` (a set), `SchedulePreference` (a set of shifts), `DeliveryExperience(years, platforms)`, `StartDate`, `Language`, `Answer(value, raw_quote, confidence)`, `Outcome`, `DisqualificationReason`, `EscalationReason`. Each answer value knows its own criterion, so an answer can't be filed under the wrong one. **Entity inside the aggregate:** `Message(role, text, sent_at, language)`.

**Domain services and policies** (pure functions):
- **`ScreeningFlow`** decides the next action from the aggregate's state: `Ask(criterion)`, `AskPlatforms` (the follow-up to experience), `Clarify(criterion, reason)`, `ConfirmRecap`, `Close(outcome)` or `Escalate`. **This is the state machine from section 2.**
- **`EligibilityPolicy`** holds the knockout rules.
- **`ReengagementPolicy`** decides, given the time since the last message and the nudges already sent, whether to nudge, how many times, and when to mark the screening abandoned.

**No domain events for now** (see 3.2). The aggregate stores what analytics needs as state: outcome, outcome stage, timestamps and nudges sent.

**What the domain does *not* do:**
- **Natural-language parsing.** The LLM adapter turns "en dos semanas" into a proposed ISO date with the raw quote attached. The domain only validates the result (not in the past, within the hiring horizon), using `Clock`.
- **Looking up the service area.** The application layer resolves the text to a `Location` through the `ServiceAreaDirectory` port and passes the coverage result into the aggregate. The aggregate then applies the rule "not covered ⇒ disqualified".

### 3.5 Ports (Screening)

| Direction | Port | Implemented by |
|---|---|---|
| Inbound | `StartScreening`, `HandleApplicantMessage`, `SendDueNudges`, `EraseApplicantData` | FastAPI routes, scheduler job |
| Inbound | `HandleSpokenMessage` (audio → transcript → `HandleApplicantMessage`), `SpeakAgentMessage` | FastAPI routes (section 6, voice) |
| Outbound | `ScreeningRepository` (each call its own transaction), `UnitOfWork` (only for the two writes that span the Screening and the Candidate: qualifying and erasure) | SQLModel adapter (+ in-memory fakes for tests) |
| Outbound | `CandidatePipeline`: `submit(QualifiedApplicant)` | Translation adapter → Recruitment's `CreateCandidate` inbound port |
| Outbound | Read models: `ScreeningStatsReadModel`, behind the `GetScreeningStats` query service (analytics) | SQL adapter in `read_model/` (section 3.6) |
| Outbound | **`MessageExtractor`**: `extract(ExtractionContext) -> Extraction` | PydanticAI extraction agent (+ a scripted fake for tests) |
| Outbound | **`ReplyWriter`**: `write(ReplyContext) -> str` | PydanticAI reply agent (+ a fake for tests) |
| Outbound | `ScreeningSummariser`: `summarise(screening, transcript) -> Summary` | PydanticAI adapter |
| Outbound | `ServiceAreaDirectory`, `KnowledgeBase` | YAML / FAQ-file adapters (later a vector store for RAG) |
| Outbound | `Clock`, `IdGenerator` | System clock, UUID generator |
| Outbound | `MessageTemplates`: greeting, nudges, "please send that again" | Fixed wording, not generated: the greeting carries the AI disclosure and consent request, and WhatsApp needs pre-approved templates for nudges |
| Outbound | `ApplicantMessenger`: `send(screening_id, text)` for unprompted messages (nudges) | No-op on the web chat (the transcript is the delivery); WhatsApp Business API later |
| Outbound | `SpeechToText`: `transcribe(wav) -> str`; `TextToSpeech`: `speak(text, Voice) -> wav` | Parakeet and Piper on ONNX Runtime, in-process (section 6); optional, so `None` when the models aren't installed |

**How the LLM fits in without breaking the hexagon:**
- The two LLM adapters are ordinary outbound adapters: they take a read-only context and return data. They have no database access, no business rules and no way to change state.
- **Apply** happens in the use case. It turns each proposal into a value object (resolving places through `ServiceAreaDirectory`) and calls the aggregate's methods in an order the code chooses: abuse and opt-out first, then consent, then answers in asking order, then the recap. A proposal that can't become a valid value becomes a clarification.
- Every state change goes through aggregate methods, so the invariants hold whatever the model extracts.
- The reply is written after the apply step, so it always reflects what the code decided.

**One turn through the layers:**
```
HTTP POST /screenings/{id}/messages          (inbound adapter: JSON → ApplicantMessage)
  → HandleApplicantMessage.execute(message)  (application)
      repository: load Screening; screening.receive(message); save     ← candidate's words are never lost
      extraction = extractor.extract(ExtractionContext.of(screening))      ← LLM call 1: read
      effects = apply(extraction): proposals → value objects → Screening aggregate methods
                (invariants; the code decides, in memory)
      reply = reply_writer.write(ReplyContext.of(screening, effects))       ← LLM call 2: write
                (NO transaction open during either LLM call)
      screening.reply(reply)
      if outcome is Qualified:
          [UoW] save Screening (version check);
                candidate_pipeline.submit(...)  → Recruitment CreateCandidate
                commit
      else: repository: save Screening (version check)
  ← ReplyDTO                                  (inbound adapter: result → JSON)
```

### 3.5a Unit of work: where it's needed and why

A unit of work is needed only when **one use case changes more than one aggregate, and the changes must all succeed or all fail**. Everything else changes a single aggregate, and its repository commits each call itself: one aggregate, one transaction. The version check on save gives optimistic locking either way, so it needs no unit of work.

Each repository starts and ends its own transaction. Inside an open unit of work it joins that one instead. Sessions come from SQLAlchemy's `async_scoped_session`, scoped to the running asyncio task. A request is one task, so it has one session, and concurrent requests never share one. `platform/db.py`'s `transaction()` takes the task's session: if the unit of work has marked it as open, the call joins it; otherwise the call commits when it returns and the session is released. Only two writes span aggregates, and both cross from the Screening to the Candidate. For those, Screening's `UnitOfWork` opens a transaction. The screening repository and Recruitment's own `CreateCandidate` or `EraseCandidate`, reached through `CandidatePipeline`, all join it. Then one `commit()` writes both, or leaving without it discards both. Neither the use cases nor Recruitment know about sessions, and Recruitment has no unit of work of its own, since every recruiter action changes one candidate.

The alternative is eventual consistency: save the Screening, then create the Candidate afterwards (an outbox, a DBOS workflow, or a sweep for qualified screenings without a candidate). That is the stricter DDD rule (one aggregate per transaction), but it adds a gap to cover and more moving parts for a handover that can't be refused. It isn't a saga either, since there is nothing to compensate. The atomic handover is the simpler choice at this size; if the contexts ever split into separate services, it becomes an event.

| Flow | What must be atomic | What goes wrong without it |
|---|---|---|
| **HandleApplicantMessage**, when the outcome is Qualified | Saving the Screening **and** creating the Candidate | A qualified applicant is saved but never reaches the recruiter queue. Losing candidates is exactly the client's problem. |
| **EraseApplicantData** (GDPR) | Anonymising the Screening **and** the Candidate | A half-erased person is a compliance failure. |
| **SendDueNudges** | **One transaction per screening** (record the nudge + append the message, through the repository), not one for the whole batch. The nudge is **idempotent**: a unique `(screening_id, nudge_number)` key, claimed before sending (at most once). | One failure would roll back every nudge, or a nudge would be recorded but never sent. Without idempotency, a re-run after a crash could send a candidate the same reminder twice. |
| Normal turns, StartScreening, recruiter actions | One aggregate | Nothing to coordinate: the repository's own transaction is enough, so these use cases don't get a unit of work. |

**Two rules for `HandleApplicantMessage`:**
1. **No transaction stays open across the LLM calls.** The inbound message is saved first. Extract, apply and reply then run against the aggregate in memory, and the result is saved last (with the candidate, in the unit of work, if the turn qualified the applicant). A slow or failed LLM call can't hold locks, and the candidate's message is already safe.
2. **Optimistic locking** through `Screening.version`. If two messages arrive close together ("hola" … "soy Ana"), the second save sees that the version has moved on and fails. The turn is then retried against the fresh state, so neither message overwrites the other. In production with WhatsApp, also process messages one at a time per screening (a queue partitioned by screening ID).

### 3.6 Recruitment, and reads through query services

- **Recruitment.** A `Candidate` aggregate with these invariants: valid pipeline transitions only, and a rejection needs a reason. Commands: `CreateCandidate` (called by Screening's `CandidatePipeline` adapter), `ShortlistCandidate`, `RejectCandidate`, `AddRecruiterNote`, `ScheduleInterview` (bonus).
- **Reads go through query services, not repositories.** This is the lightweight form of command/query separation: the same database and the same tables, with no projections, no separate read tables and no eventual consistency. The queries involved:

| Query | Why a repository is the wrong tool |
|---|---|
| Recruiter candidate list (filter by status, city, outcome, date; sort; paginate) | Repositories do `get(id)` and `save()`. Filters and paging belong to the UI and would leak into the domain's interface, or force us to load every aggregate and filter in Python. |
| Candidate detail (summary, answers with raw quotes, transcript, notes) | Spans both contexts. A query is allowed to join tables across contexts; writes never are. |
| Analytics: completion rate, drop-off by stage, average duration, outcomes by city | These are `GROUP BY` counts. No aggregate represents a drop-off rate. |

  Each query is an application **query service**, called through an inbound port exactly like a use case: `ListCandidates`, `GetCandidateDetail` and `GetPipelineOverview` in Recruitment, `GetScreeningStats` in Screening. A query service reads through an outbound **read-model** port that returns read DTOs, never aggregates. SQL adapters in `adapters/outbound/read_model/` implement those ports, one module per read model, apart from `persistence/` (the write side). Commands go through aggregates, which exist to protect invariants; reads don't need that protection.

### 3.7 Repository and package layout

**The monorepo.** A uv workspace for Python and a pnpm workspace for TypeScript, sharing one root:

```
/
  pyproject.toml          # uv workspace root: [tool.uv.workspace] members = ["api"]; shared dev tools (ruff, ty, pytest)
  uv.lock
  pnpm-workspace.yaml     # packages: ["web"]
  package.json            # root scripts: dev (api + web together), gen:api-types, lint, test
  pnpm-lock.yaml
  api/                    # Python (uv workspace member)
  web/                    # React + TS (pnpm workspace member); outside the hexagon, talks only to the HTTP API
  docs/                   # Phase 1 process design, architecture notes, sample conversations
```

The two halves are linked by **one generated contract**:
- `api` exports its OpenAPI schema.
- `pnpm gen:api-types` turns it into `web/src/api/generated.ts` with Orval: typed fetch functions plus TanStack Query hooks.
- CI regenerates the types and fails if the result differs from what's committed, so the frontend can't drift from the API.

**The `api/` directory:**

```
api/
  pyproject.toml                      # package "sazon-api"; runtime deps; [tool.importlinter] contracts
  alembic.ini
  migrations/                         # Alembic env + versions (one SQLModel metadata for all contexts)
  data/                               # service_areas.yaml, faq.md: reference data, not code
  src/sazon/
    shared_kernel/                    # deliberately tiny: ScreeningId/CandidateId, Language, Clock protocol
    screening/                        # ── bounded context (core)
      domain/                         # pure Python: no framework imports
        screening.py                  # aggregate root + Message entity
        values.py                     # FullName, Location, Availability, Answer[T], Outcome, …
        criteria.py                   # the criteria and which ones are knockouts
        flow.py                       # ScreeningFlow: the state machine (next action)
        eligibility.py                # EligibilityPolicy
        reengagement.py               # ReengagementPolicy
        errors.py
      application/                    # use cases + ports: depends only on domain
        ports/
          inbound.py                  # use-case Protocols (StartScreeningPort, …); use_cases/ holds the same names without Port
          outbound.py                 # ScreeningRepository, UnitOfWork, MessageExtractor, ReplyWriter, ScreeningSummariser,
                                      # ServiceAreaDirectory, KnowledgeBase, CandidatePipeline, Clock,
                                      # ScreeningStatsReadModel
        use_cases/                    # one module per use case (the write side)
          start_screening.py
          handle_applicant_message.py # extract → apply → reply
          send_due_nudges.py
          erase_applicant_data.py
        queries/                      # the read side: query services (GetScreeningStats) + read DTOs
        dto.py                        # commands, ExtractionContext, Extraction, ReplyContext, QualifiedApplicant
      adapters/
        inbound/                      # call INTO the application
          http.py                     # FastAPI router + Pydantic request/response schemas
          scheduler.py                # DBOS scheduled workflow → SendDueNudges
          voice.py                    # bonus
        outbound/                     # called BY the application (implement outbound ports)
          persistence/                # the write side: SQLModel tables, mappers, repositories, UoW
          read_model/                 # the read side: SQL read models behind the query services
          llm/                        # PydanticAI extraction + reply agents, prompts (ES/EN), summariser
          service_areas.py            # YAML-backed directory (aliases, fuzzy matching)
          knowledge.py                # FAQ knowledge base
          candidate_pipeline.py       # the ONE cross-context adapter → Recruitment's inbound port
    recruitment/                      # ── bounded context (supporting); same shape, much smaller
      domain/candidate.py
      application/{ports/, use_cases/, queries/, dto.py}  # queries/: ListCandidates, GetCandidateDetail, …
      adapters/inbound/http.py
      adapters/outbound/{persistence/, read_model/}
    platform/                         # technical plumbing shared by adapters, NOT domain:
                                      # settings, async DB engine + task-scoped sessions, logging/Logfire
    bootstrap.py                      # composition root: builds adapters, injects them into use cases
    main.py                           # create_app(): FastAPI, mounts each context's router, lifespan
  tests/
    screening/
      domain/                         # pure unit tests, no fakes needed
      application/                    # use cases with in-memory repo + fake extractor and reply writer
      adapters/                       # SQLite persistence; LLM adapter with PydanticAI TestModel
    recruitment/
    contract/                         # one test suite per port, run against the fake AND the real adapter
  evals/                              # scenario runner, personas, results; costs money, so not in default pytest
```

**How to read it:**
- **Contexts first, then layers.** The top-level split is by bounded context (`screening/`, `recruitment/`); layers sit inside each one. A context reads as one self-contained unit, and pulling one out into its own uv workspace package later is a move, not a refactor. Splitting by layer first (`domain/screening`, `domain/recruitment`, …) would scatter each context across the tree.
- **Inside each context, the three hexagon layers.**
  - `domain/` is flat: about six modules, so no sub-packages.
  - `application/` holds the ports and use cases.
  - `adapters/` is split into **`inbound/`** and **`outbound/`**, so the side of the hexagon is visible from the path.
- **Adapters are one file until they need to be more.** `http.py` and `service_areas.py` are single modules. Only `persistence/`, `read_model/` and `llm/` are packages, because they genuinely have several parts (tables + mappers + repositories + UoW; one module per read model; extraction agent + reply agent + prompts + summariser).
- **`platform/` is not a layer.** It is technical plumbing that several adapters share (settings, database engine and session, observability). Domain and application code never import it. Keeping it separate stops it ending up in `shared_kernel/`.
- **`shared_kernel/` is kept tiny on purpose.** Only things both contexts genuinely mean the same way: IDs, `Language`, the `Clock` protocol. Anything more would couple the contexts.
- **`bootstrap.py` is the only place that knows every concrete class.** `main.py` only builds the FastAPI app. The eval runner also calls `bootstrap`, so both run exactly the same wiring.
- **Tests mirror the source tree.** Evals live outside `tests/` because they call real models, cost money and are non-deterministic. They're run on purpose, not on every `pytest`.

**What `import-linter` enforces** (in `api/pyproject.toml`):
- For each context: `adapters` → `application` → `domain`. `domain` may import only `shared_kernel` and the standard library.
- `screening` and `recruitment` are independent of each other, with one allowed exception: `screening.adapters.outbound.candidate_pipeline` → `recruitment.application.ports.inbound`.
- `platform` may be imported only by `adapters`, `bootstrap` and `main`.

**Alternative considered:** making each bounded context its own uv workspace package (`api/screening`, `api/recruitment`). Then the dependencies declared in each `pyproject.toml` would enforce the boundaries physically. That is stronger than `import-linter`, but it means more packaging overhead for two contexts. It's worth mentioning as the next step if the codebase grows.

### 3.8 Trade-offs (to raise in the presentation)

- **More code.** There are mapping layers between domain ↔ ORM and domain ↔ API DTOs, and duplicated shapes. Mitigations:
  - only two contexts, one aggregate each
  - manual dependency injection
  - no domain events or event bus until a second consumer needs them
  - query services for reads, so the dashboard skips the domain mapping entirely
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
  - **The API client is generated from FastAPI's OpenAPI schema with Orval**: typed fetch functions and TanStack Query hooks. The HTTP adapter's Pydantic schemas are then the single source of truth for the API contract, and the frontend can't drift from the backend. (Orval rather than `openapi-typescript`, because TypeScript 7 is the native compiler with no JavaScript API, and `openapi-typescript` depends on that API.)
  - **TypeScript 7** for type checking, **Biome** for linting and formatting (typescript-eslint doesn't support TypeScript 7 yet), and Vitest + Testing Library for tests.
- **Storage: SQLModel + Alembic** in the persistence adapter, on SQLite now and Postgres later.
  - **Async end to end.** Endpoints are `async def`, the I/O ports (repositories, read models, LLM agents, messenger) are coroutines, and the adapters use SQLModel's `AsyncSession` over `aiosqlite` (`psycopg` async on Postgres). A conversation turn spends most of its time waiting on two LLM calls, and async waits without holding a worker thread. The domain stays synchronous: it does no I/O.
  - Settings and Alembic keep the plain database URL; `make_engine` switches it to the async driver. SQLite runs without a connection pool, because a pooled connection belongs to the event loop that opened it, and the tests and evals drive one database from more than one loop.
  - **SQLModel is used only for table models** (`table=True`). The domain objects and the API schemas stay separate, joined by explicit mappers.
  - That means deliberately *not* using SQLModel's headline feature, one class for table, API and validation, because that would tie the domain and the API to the database shape.
  - What we still get: less boilerplate than plain SQLAlchemy, Pydantic-style typed models and a typed `select()`.
  - Because SQLModel sits on SQLAlchemy, anything it doesn't cover (some async or relationship typing cases) can drop down to SQLAlchemy inside the same adapter.
  - There are tables for the screening, its messages, the answers (also stored as JSON) and the candidate. A `version` column supports optimistic locking. The query services read these same tables; there are no extra read tables.
- **LLM layer: PydanticAI**, used only inside the `llm` outbound adapter. See section 2b.
- **Architecture checks: `import-linter`** in CI. Also `ty` (Astral's type checker), `ruff` and `pytest`.
- **Toolchain pinned with proto** (`.prototools`): Python 3.14, Node 26, pnpm 12, uv 0.13. (3.14, not 3.15: ONNX Runtime, which voice needs, has no 3.15 wheels yet, and nothing here uses 3.15.)
- **Speech: ONNX Runtime**, in the `speech` outbound adapter: Parakeet TDT 0.6B v3 via `onnx-asr`, Piper via `piper-tts`. See section 6.
- **Scheduling and durable execution: DBOS**, on SQLite now and Postgres in production (only the URL changes).
  - **Re-engagement polls rather than keeping a timer per candidate.** A DBOS cron workflow (an inbound adapter) runs `SendDueNudges` every few minutes. The use case asks the database who is due and `ReengagementPolicy` decides. When a candidate replies there is nothing to cancel: they simply stop being due.
  - **Why DBOS:** schedules and workflow checkpoints live in the database. An interrupted run resumes after a crash, and each tick gets a deterministic workflow ID, so the same scheduled time never runs twice, even across processes (verified on SQLite with two processes sharing the database). There's no broker to run, and the production change is just a connection string.
  - **Still idempotent:** DBOS runs are at-least-once, so `SendDueNudges` keeps its own guarantee (see the table in 3.5a). DBOS stops duplicate *ticks*; idempotency stops duplicate *messages*.
  - **Alternatives considered:**
    - APScheduler: in-process, so every API instance runs the job, and there's no durability.
    - Celery + beat: needs a broker plus extra processes, and its async support is weak.
    - Taskiq: async-native, the right choice if we later need a general task queue, but needs a broker.
    - BullMQ: Node.js only.
  - DBOS is used only in inbound adapters and `platform/`. import-linter forbids it in the domain and application layers.
  - **Where workflows run** (checked in DBOS 3.7's source and confirmed by experiment):
    - **In the API process.** DBOS is a library, not a separate service. `DBOS.launch()` in the app's startup hook starts background threads: a scheduler thread, which writes each cron tick into the database as a queued workflow, and queue threads, which pick queued workflows up and run them. The database is the queue, so any process running DBOS can execute the work. With several processes, one holds a database lease and does the firing.
    - **`def` workflows run on DBOS's thread pool** (`dbos-executor-N` threads).
    - **`async def` workflows run as tasks on the API's own event loop**, because DBOS adopts the loop that was running when it launched.
    - **So the nudge sweep is an `async def` workflow** with an `async` step. It awaits the database like any request on the same loop, and its session is scoped to its own task.
    - Sharing the process is fine at this scale. See section 7 for when to move background work into its own worker.

## 4. Data model (screening fields)

| Field | Type / normalized form | Validation | Outcome |
|---|---|---|---|
| full_name | str | Required; at least 2 tokens. Don't block on weird names; confirm instead. | — |
| has_license | bool | Must be clearly yes/no. "Getting it next month" counts as ambiguous: clarify, then DQ with a "come back when you have it" message. | **No ⇒ DQ** |
| city / zone | `{country, city, zone}` | Must match `service_areas.yaml` (aliases + fuzzy match + LLM normalisation). | **Outside the area ⇒ DQ** (offer a waitlist) |
| availability | enum[] {full_time, part_time, weekends} | Must map to the enum. Multiple values allowed. | — |
| preferred_schedule | enum[] {morning, afternoon, evening, flexible} | Must map to the enum. | — |
| experience | `{years: float, platforms: [str] \| null}` | years ≥ 0; "none" is valid (0 years). `platforms` is null until the apps follow-up is answered. Normalise platform names (Glovo, Uber Eats, Rappi, DiDi Food, Just Eat…). | — |
| start_date | ISO date + raw text | Parse relative dates ("next Monday", "en dos semanas") against today; must not be in the past. | — |
| *(meta)* language, consent, sentiment, status, drop_off_stage, summary | | | |

Each field keeps its `raw_answer` and a `confidence` so recruiters can see what the candidate actually said.

## 5. Conversation stages (Phase 1 doc outline)

1. **Greeting + consent.** Introduce the agent, the role, roughly how long screening takes (~3 min), and ask for data-processing consent (GDPR). No consent ⇒ end politely.
2. **City / zone** ← knockout question. Asked first: it rules out applicants outside our cities before they answer anything else, and it settles the country (below).
3. **Name.**
4. **Driver's license** ← knockout question
5. **Availability → schedule**
6. **Experience → apps.** Two questions, since a message asks one: years first, then (if they've delivered and didn't already say) which apps. The apps question is asked once; no answer to it still moves on.
7. **Start date**
8. **Confirm.** Show a short recap: "Is this right?" The candidate can correct any field.
9. **Outcome**
   - *Qualified*: thank them, explain next steps, (bonus) offer interview slots, notify the recruiter dashboard.
   - *Disqualified*: kind, specific reason, waitlist offer where relevant; nothing goes to the recruiter queue.
   - *Escalate*: abuse, repeated confusion, or the candidate asks for a human ⇒ flag for a recruiter.

Knockout questions come first so neither side wastes time. The candidate can answer several fields in one message, and the state machine skips anything already filled.

**Country and language are separate.** An applicant in Mexico or Spain may want English.
- *Language* (Spanish or English) follows the applicant: the greeting uses the apply link's `?lang=` or the browser's language, then Sofía replies in whatever language they write or speak, and switches when asked. The model only reports what a message is written in (Spanish, English, mixed or unclear) and whether it asks for a language; code decides, so a mixed message like "I can start mañana" never flips a Spanish chat to English.
- *Country* (Spain or Mexico) decides which Spanish Sofía writes (carnet / licencia de manejo, móvil / celular), which voice reads it, and, until the city is known, the time zone for the nudges' quiet hours. It starts as a guess, the apply link's `?country=` (the ad knows where it ran), else the device's time zone, else the browser language's region, and the answer to the first question replaces it. Asking "which language?" up front was rejected: it adds a question for everyone, and they'd switch anyway the moment they wrote in the other language.

**Edge cases to cover in the doc and the evals:** stops responding (nudges at ~2h and ~24h, then abandoned at ~72h with the drop-off stage recorded); ambiguous answers (one clarification, then a best guess flagged low-confidence); switching language mid-conversation (reply in the language of the latest message; a mixed or one-word message keeps the current one); correcting an earlier answer; asking questions (pay, vehicle, hours: answer from the FAQ, then return to the flow); off-topic or prompt-injection attempts; abusive input; opting out or asking to delete data; very short "yes/ok" answers; multiple fields in one message.

**Tone:** messaging, not email. 1–2 short sentences, one question per message, warm and informal (*tú* in both Spain and Mexico), light emoji at most. The recap is the one longer message: it repeats every answer, as a single natural sentence rather than a list.

## 6. Bonus features — choose for depth (only 10% of the grade)

Recommended order, by value to the client and how well each fits the architecture:
1. **Multi-language + code-switching.** Nearly free with this design, and essential for the client.
2. **Tests + evals.** Unit tests for the validators and state machine, plus a scenario simulator in which an LLM plays personas (no license, out of area, goes silent, Spanglish, troll). This also strengthens the 40% technical score.
3. **Re-engagement + analytics.** Directly targets the "60% don't answer" problem. Show completion rate, drop-off by stage and average duration on the dashboard.
4. **Guardrails.** Mostly covered by the "code decides" design. Add injection and abuse handling plus PII notes.
5. **Voice (the "Great" tier).** Built last, as adapter work only (below).
6. *Design-only (cheap, good for the presentation):* ATS API spec, deployment and scaling to 10K/week.

### Voice: speech in and out, on our own servers

Applicants can answer by voice and listen to Sofía. Many delivery riders would rather talk than type, especially on a phone with gloves on or in a second language.

**Speech is only a way in and out; the conversation doesn't change.** A voice message is transcribed and the transcript goes through `HandleApplicantMessage` like a typed message: same extraction, same rules, same reply. Two use cases and two ports carry it:
- `HandleSpokenMessage`: `SpeechToText` turns the WAV into text, then it calls `HandleApplicantMessage` with the message marked `spoken`. The extraction prompt is then told that names, apps and places may be misheard ("Lobo" for Glovo), to read a near-sound-alike as what was meant and to mark that answer unsure. The applicant sees the transcript in the chat, and the recap lists only what was recorded, so a mishearing is caught before it reaches a recruiter.
- Names are the weak spot: an unusual surname ("Spiers") comes out as a real word or a commoner name ("Spears"), and nothing in the text shows it's wrong. So when a name comes from a voice message, Sofía spells back what she recorded and says the applicant can type it if it isn't right; a typed correction goes through the normal correction path. Apps get the same help in the extraction prompt ("Delivery" for Deliveroo).
- Numbers that sound alike ("fifteen"/"fifty") are caught by a domain rule that applies to typing too: more than 30 years of delivery work is checked once, then kept and flagged as unsure.
- `SpeakAgentMessage`: one of Sofía's messages, read aloud by `TextToSpeech`. Only the agent's own messages, picked by position in the transcript, so the endpoint can't be made to say anything else. Spanish applicants hear the voice of the screening's country (Mexico or Spain; Spain until it is known), English applicants a British voice. Links and emoji are left out of the speech.

**Why models on our servers, not the browser's or a cloud API.** The browser's own speech recognition varies by browser (Chrome sends audio to Google; Firefox has none), so accuracy and where the audio goes would depend on the applicant's phone. A cloud speech API is a fine production option, but it means another processor of applicants' voices (personal data under GDPR and Mexico's LFPDPPP) and another contract. Open models on ONNX Runtime run on a CPU in the API process, cost nothing per minute, and keep the audio with us. The ports make this a deployment choice: a cloud adapter would be one more class.

**Speech to text: NVIDIA Parakeet TDT 0.6B v3** (int8 ONNX export, through `onnx-asr`). It covers Spanish, English and 23 other European languages, detects the language of each message, so Spanglish works, and returns punctuated text. Whisper was the alternative; Parakeet is smaller and much faster on a CPU, and the measurements below were good enough not to look further. Measured here on short answers spoken by the macOS voices (Spain, Mexico, UK), on a laptop CPU:

| Clips | Word error rate | Typical misses |
|---|---|---|
| Spain (6) | 4% | "Lobo" for Glovo |
| Mexico (4) | 9% | "Narbarte" for Narvarte, "Planeta" for "La neta" |
| Spanglish (2) | 6% | "licencia" for "license" (same meaning) |
| English (3) | 32% | Mostly one robotic voice: "three days within the room" for "three years with Deliveroo" |

About 55 ms to transcribe a 3-second clip, after a 0.4 s load at startup. These are synthetic voices on a handful of clips, enough to choose a model, not to promise an accuracy figure: before going live, record real applicants (with consent) and add their misheard answers to the eval.

**Text to speech: Piper** (ONNX) voices for Spain, Mexico and British English. It speaks an 8-second message in about 0.2 s on the same CPU.

**In the chat.** An empty composer offers a mic button instead of Send: tap to record, then send or discard, like a WhatsApp voice note without holding the button. The browser records in whatever format it supports and converts to a 16 kHz mono WAV before uploading, which is what Parakeet hears and keeps a minute under 2 MB. After a voice message, the reply is read aloud; each of Sofía's messages has a Listen button. If the microphone is refused, the applicant is told they can type. Recording stops Sofía's audio, so she doesn't talk over the applicant (echo cancellation would otherwise suppress their voice). The API logs each voice message's length and loudness, never its words, so a "didn't catch that" can be traced to the recording or the model. Voice is optional: `pnpm models:fetch` downloads the models, the API turns voice on only when it finds them, and `GET /api/voice` tells the chat what to show.

**Licences.** Parakeet is CC-BY-4.0; the voices are CC-BY-3.0 (Spain), Apache-2.0 (Mexico) and public domain (UK). All allow commercial use with attribution. **The `piper-tts` package is GPL-3.0** (it bundles espeak-ng). Running it as a service is fine, but before we hand the code to a client to run themselves, legal should look at it. The alternative is a permissively licensed engine or a hosted voice behind the same `TextToSpeech` port.

**At scale.** Both models load once at startup and stay in memory. Inference is CPU-bound, so it runs in worker threads, keeping the event loop free for other conversations. Overlapping requests run in parallel without a lock: ONNX Runtime sessions support concurrent runs, and Piper locks its one global (espeak-ng) itself. Eight overlapping transcriptions gave the same text as eight in turn, in 60% of the time. At 10K conversations a week, even if everyone spoke, that is a few seconds of CPU a minute. Past that, speech moves to its own service (it scales on audio minutes, not requests, and could use a GPU), with the adapters calling it over HTTP. **On WhatsApp**, voice notes arrive as Ogg/Opus files: the webhook converts them to WAV and calls the same `HandleSpokenMessage`.

## 7. Scaling story (10K/week ≈ 1 conversation/min on average, with bursts)

Stateless API workers behind a queue, Postgres, WhatsApp Business API webhooks, prompt caching, a small model for the cheap steps, per-conversation cost tracking, and observability (traces per turn, eval regression in CI).

**10K/week is not a throughput problem.** It's about one conversation a minute, and a nudge sweep reads a few hundred rows. What changes at that scale is *reliability*: several API instances, retryable outbound sends, crash recovery. The plan:
- **DBOS moves from SQLite to Postgres** by changing its URL. Scheduled ticks are then deduplicated across instances, and durable workflows can also carry retryable steps such as WhatsApp sends.
- **Due screenings are selected with `FOR UPDATE SKIP LOCKED`**, so concurrent sweeps don't do the same work twice. Idempotency remains the guarantee; locking is only an efficiency measure.
- **A general task queue (Taskiq) comes in only if** there's work DBOS doesn't suit, such as high-volume fan-out. It would arrive together with the transactional outbox.

**Where background work runs.** DBOS workflows run inside whatever process launched DBOS (section 3.9). There are three ways to deploy that:

| | A. One process | B. Second process, same machine | C. Separate worker service |
|---|---|---|---|
| What it is | uvicorn runs the API and DBOS together | `python -m sazon.worker` next to uvicorn | Own container or service, **same image, different command** |
| Isolation | None: shared interpreter lock, event loop and connection pool | Own interpreter lock, but shared memory and machine | Full: separate failure domain, resources and restarts |
| Scaling | Together | Together | Independent: API on request rate, workers on queue depth |
| Database | SQLite is fine | SQLite still works (shared file) | Needs Postgres |

- **Build and demo: A.** The only background work is a nudge sweep every few minutes.
- **Production: C.**
  - B's only advantage is sharing a SQLite file, and production needs Postgres anyway (several API instances, cross-instance coordination in DBOS). Container platforms also expect one process type per container: a "web" and a "worker" from the same image.
  - B is right only on a single VM with no orchestrator, such as systemd on one machine.
- **What actually moves to the worker is the conversation turn, not the sweep.** WhatsApp's webhook expects a quick `200 OK`, but a turn's two LLM calls take 1–2 s or more, longer with retries. So the webhook saves the inbound message, enqueues a DBOS workflow and returns. The worker runs `HandleApplicantMessage`, with the LLM calls and the send as retryable steps.
- **Routing is configuration, not a redesign.** Schedules and conversation workflows target named DBOS queues (`background`, `conversations`). Workers call `DBOS.listen_queues([...])` with those names; API instances listen to none. A setting such as `SAZON_PROCESS_ROLE=api|worker|all` controls this, with `all` locally (option A).
  - Verified with two processes sharing one database: the worker ran all 6 scheduled ticks and the API process ran 0.
  - `sazon/worker.py` is just another inbound entry point. It calls `bootstrap.build`, launches DBOS and blocks without serving HTTP. Use cases, composition root and hexagon are unchanged.
- **Sizing.** At a 10× peak there are about 10 active conversations, each I/O-bound waiting on the LLM. **Two API instances and two workers** is plenty; the second of each is for availability, not load.
- **Deploy API and worker together from one image.** DBOS ties workflow recovery to the application version, and scheduled ticks go to the latest version, so the two must not drift apart.

## 8. Build order

1. Phase 1 doc (1–2 pages) — from section 5.
2. Monorepo skeleton (uv + pnpm workspaces, `api/` + `web/`, root scripts) + `import-linter` contracts, then the Screening domain (the aggregate, value objects, `ScreeningFlow`, policies) with unit tests. No frameworks yet.
3. Application layer: ports, use cases (including the apply step), tested with in-memory adapters and fakes of the LLM ports.
4. LLM adapters (PydanticAI extraction and reply agents, instructions, output validators).
5. Eval harness + first model comparison, then lock in the LLM choice.
6. Persistence adapter (SQLModel + Alembic) + summariser + Recruitment context + `CandidatePipeline` adapter + query services (dashboard and analytics).
7. HTTP inbound adapter (FastAPI) → React candidate chat + recruiter dashboard.
8. Bonus features: language → re-engagement (DBOS scheduled workflow) → voice (another inbound adapter).
9. README, sample conversations (exported from evals), demo video.
