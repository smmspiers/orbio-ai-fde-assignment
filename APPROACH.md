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

## 3. Components

```
app/
  core/
    models.py        # Pydantic: CandidateProfile, ScreeningFields, enums, ConversationState
    validation.py    # field validators, service-area matching, DQ rules
    state_machine.py # stages, transitions, next-action logic (no LLM, fully unit-tested)
    agent.py         # orchestrates the turn loop
    llm.py           # thin LLM client interface (real provider + fake for tests)
    prompts/         # system persona, extraction, response, summary (ES/EN)
  channels/
    web_chat.py      # chat UI (WhatsApp-style) — core channel
    voice.py         # bonus: voice adapter that reuses the same agent core
  recruiter/
    dashboard        # candidate list, filters, detail view, actions, CSV export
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
- **Python + FastAPI**: one service that serves the chat API, the channel webhooks and the recruiter dashboard.
- **Frontend**: Jinja + HTMX keeps everything in Python and feels like a product. Streamlit is faster to build but looks like a prototype. React is the most polished but adds the most to build.
- **Storage**: SQLite + SQLModel. Tables: `candidates`, `conversations`, `messages`, `events` (stage transitions, which drive analytics and drop-off tracking). The extracted fields are also stored as JSON.
- **LLM**: Claude, with a mid-tier model for the conversation and a small fast model for summaries and classification. Justification: reliable structured output, strong Spanish/English, and prompt caching to cut cost on the long shared system prompt. Hide the model behind `llm.py` so it can be swapped or faked in tests.
- **Scheduler**: APScheduler (or a simple polling loop) for re-engagement.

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
3. LLM integration (`llm.py`, prompts, agent loop).
4. Storage + post-conversation summary.
5. Web chat UI + recruiter dashboard.
6. Bonus features: language → evals → re-engagement/analytics → voice.
7. README, sample conversations (exported from evals), demo video.
