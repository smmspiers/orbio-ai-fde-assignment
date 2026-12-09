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

- A **deterministic state machine** owns the process: which fields are still missing, which stage comes next, and whether the candidate is qualified or disqualified.
- The **LLM** handles the language: understanding messy answers, pulling out structured fields, and writing natural replies in the right tone and language.
- **Validation is plain Python** (Pydantic plus business rules). It is never left to the LLM.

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

**Every turn is extract → apply → reply: two model calls, with the code deciding in between.** The reply depends on things only the code knows: is that date in the past, is Vallecas a place we serve, does "no tengo carnet" disqualify, what comes next. So it can't be written by the same call that reads the applicant's message.

Each turn uses two PydanticAI agents. Their parts map directly onto "the LLM proposes, the code decides":

| PydanticAI feature | How it's used here |
|---|---|
| `extraction_agent`, `output_type=Extraction` | Reads the candidate's message and returns plain data: proposed field values (each with the raw quote and a confidence), consent, recap confirmation, a question for the FAQ, a request for a human, opt-out, abuse, and the message's language. It has no tools and can't change anything. |
| Our code, between the calls | Validates the proposals, applies the rules and runs the state machine (steps 2–3 of the loop). |
| `reply_agent`, `output_type=AgentReply` | Writes the message from what the code decided: what happened this turn (saved, needs clarification, disqualified…), the next action, any FAQ answer, and the language. |
| `@agent.instructions` (dynamic) | Built each turn from the state machine. The extraction agent is told what was just asked, so a bare "sí" means consent or confirmation as appropriate, and today's date, so "en dos semanas" becomes a date. |
| `@agent.output_validator` + `ModelRetry` | Checks on the reply: short enough for a chat message, one question, the right language. Checks on the extraction: each proposal has the right shape for its criterion. A failure goes back to the model to retry instead of reaching the candidate. |
| A separate small `summary_agent` with `output_type=CandidateSummary` | Writes the post-conversation summary and recruiter notes. |
| The transcript as context | Both agents get the recent messages in their instructions. No PydanticAI message history is stored: the transcript is the only record of the conversation. |
| A model per agent | Extraction is a structured-output task and may run on a smaller, cheaper model than the reply, which carries the tone. The evals decide (section 2c). |
| `TestModel` / `FunctionModel` | Unit tests run with no API calls; the scenario evals use the real models. |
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

## 3. Components

```
app/
  core/
    models.py        # Pydantic: CandidateProfile, ScreeningFields, enums, ConversationState
    validation.py    # field validators, service-area matching, DQ rules
    state_machine.py # stages, transitions, next-action logic (no LLM, fully unit-tested)
    agent.py         # PydanticAI agents: extraction + reply, dynamic instructions, output validators
    summary.py       # summary_agent (post-conversation)
    llm_config.py    # model choice from env (LLM_MODEL), FallbackModel, settings
    prompts/         # persona + stage guidance (ES/EN)
  api/
    chat.py          # candidate chat endpoints (SSE/WebSocket streaming)
    recruiter.py     # list/filter/detail/actions/analytics endpoints
  channels/
    voice.py         # bonus: voice adapter that reuses the same agent core
web/                 # React + TS (Vite): /apply chat + /recruiter dashboard
  src/api/types.ts   # generated from FastAPI's OpenAPI schema
  jobs/
    reengagement.py  # nudges for silent candidates, marks drop-offs
  storage/
    db.py            # SQLite via SQLModel (Postgres-ready)
  config/
    service_areas.yaml  # cities/zones per country, plus aliases
    faq.md              # bonus RAG: job details, pay, vehicle, etc.
tests/
  unit/              # validators, state machine
  evals/             # simulated-candidate scenarios (LLM plays candidate personas)
```

**Stack**
- **Backend: Python + FastAPI.** A JSON API only (no server-rendered HTML). It serves the chat endpoints, the recruiter endpoints and the channel webhooks.
- **Frontend: React + TypeScript (Vite).** One app with two areas:
  - `/apply/:id`: a mobile-first candidate chat that looks like WhatsApp. It streams replies over SSE or WebSocket.
  - `/recruiter`: the dashboard. Candidate table with filters, a detail view (summary, extracted fields, transcript), actions (advance, reject, notes) and an analytics page.
  - TanStack Query for data fetching, and Tailwind + shadcn/ui so it looks finished without spending long on design.
  - **TypeScript types are generated from FastAPI's OpenAPI schema** (`openapi-typescript`). The Pydantic models are then the single source of truth from the LLM output all the way to the UI.
- **Storage: SQLite + SQLModel**, ready to move to Postgres. Tables: `candidates`, `conversations`, `messages`, `events` (stage transitions, which drive analytics and drop-off tracking). The extracted fields are also stored as JSON.
- **LLM layer: PydanticAI.** See section 2b.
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
2. `models` + `validation` + `state_machine` with unit tests (no LLM yet).
3. PydanticAI extraction and reply agents (dynamic instructions, output validators).
4. Eval harness + first model comparison, then lock in the LLM choice.
5. Storage + post-conversation summary.
6. FastAPI endpoints → React candidate chat + recruiter dashboard.
7. Bonus features: language → re-engagement/analytics → voice.
8. README, sample conversations (exported from evals), demo video.
