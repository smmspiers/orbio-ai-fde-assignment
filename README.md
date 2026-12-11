# Grupo Sazón — AI candidate screening agent

Sofía screens delivery-driver applicants over chat, in Spanish or English, typed or spoken. She collects what recruiters need, disqualifies whoever can't take the job, nudges applicants who go quiet, and hands qualified candidates to a recruiter dashboard with a summary. Recruiters move from screening to deciding.

**Demo video:** _link to come_

| Deliverable | Where |
|---|---|
| Phase 1: screening process design | [docs/process-design.md](docs/process-design.md) |
| Working prototype | this repository: [quick start](#quick-start) |
| Architecture and decisions | [docs/architecture.md](docs/architecture.md) |
| Sample conversations | [docs/sample-conversations.md](docs/sample-conversations.md) |
| Evals | [results](#evals) · `api/evals/` |

## Quick start

The toolchain is pinned in [`.prototools`](.prototools) (Python 3.14, Node 26, pnpm 12, uv 0.13). With [proto](https://moonrepo.dev/proto):

```bash
proto install
```

```bash
uv sync
```

```bash
pnpm install
```

```bash
cp .env.example .env
```

Add an `ANTHROPIC_API_KEY` to `.env` (or the key for whichever provider `SAZON_LLM_MODEL` names). Then create the database:

```bash
pnpm db:migrate
```

Optional: about sixty demo applicants for the dashboard. They go through the real screening flow with scripted stand-ins for the LLM, so no API key is used:

```bash
pnpm seed
```

Optional: voice. Downloads the speech models (about 900 MB, once, into `models/`):

```bash
pnpm models:fetch
```

Run the API (port 8000) and the web app (port 5173):

```bash
pnpm dev
```

Then open:
- **http://localhost:5173/apply**: a new screening, in the browser's language.
- **http://localhost:5173/apply?country=MX**: as if from an ad in Mexico (Mexican Spanish and voice). Add `&lang=en` for English.
- **http://localhost:5173/recruiter**: the dashboard: candidates, detail, analytics.

## What's built

**The core screening**
- **All seven fields**: location, name, driver's licence, availability, schedule, delivery experience, start date. Several can come in one message, and answers can be corrected until the recap is confirmed.
- **Knockouts first**: location (served cities in Spain and Mexico) and licence. A failed knockout ends the screening kindly, with the reason.
- **Natural conversation**: short messages, one question at a time, unclear answers clarified, and a recap in one sentence that the applicant confirms.
- **Recruiter dashboard**: qualified candidates with an LLM summary, every answer next to the applicant's own words, the transcript, and actions (shortlist, reject with a reason, notes, book an interview).

**Beyond the core**
- **Spanish and English with code-switching**: Spain and Mexico get their own vocabulary ("carnet" or "licencia de manejo"); code, not the model, decides the reply language, so "I can start mañana" doesn't flip a Spanish chat.
- **Voice**: applicants record answers and listen to Sofía, transcribed and spoken on our own servers (Parakeet and Piper). Names heard by voice are spelled back for checking.
- **Re-engagement**: nudges after 2 and 24 hours of silence, never between 21:00 and 09:00 in the applicant's time zone; abandoned after 72 hours, with the drop-off stage recorded.
- **Analytics**: completion rate, drop-off by stage, time to complete, outcomes by city.
- **Guardrails**: the model can't change state, so prompt injection gets nowhere; abuse goes to a person; GDPR consent first; applicants can opt out or erase their data.
- **FAQ**: pay, vehicle, hours and similar questions answered from approved text, then back to the screening.
- **Tests and evals**: 351 API and 33 web tests, plus 23 simulated-applicant scenarios against the real model.
- **Scaling design**: [docs/architecture.md §7](docs/architecture.md#7-scaling-10k-a-week--one-conversation-a-minute).

## How it works

**The LLM proposes; code decides.** Each turn makes two model calls with code in between:

```
applicant message → extract (LLM) → apply rules (code) → next step (code) → reply (LLM)
```

The extraction model turns a messy message into proposed answers. Plain Python validates them, applies the knockout rules and picks the next step. Only then does the reply model write the message, from what the code decided. So the process is predictable and testable, and nobody can talk Sofía out of a disqualification.

The backend is strict hexagonal architecture with two DDD bounded contexts, Screening and Recruitment, enforced by `import-linter`. The LLM, speech, database and channel are adapters behind ports, so moving to WhatsApp or another model is an adapter change. More in [docs/architecture.md](docs/architecture.md).

**Stack:** FastAPI, PydanticAI, SQLModel and Alembic on SQLite (Postgres in production), DBOS for scheduled nudges, React 19 with TanStack Query and Tailwind, and an API client generated from the OpenAPI schema.

## Key decisions

- **Two LLM calls a turn, not one agent with tools.** The reply depends on what the code decided, and the model never controls state.
- **Claude Haiku 5.5**, chosen by the evals as the cheapest model that meets the quality bar. Changing it is one setting.
- **Location asked first.** It rules out more applicants than the licence does, and it settles the country.
- **Country and language kept separate.** An applicant in Mexico may want English; the country picks the Spanish, the voice and the time zone.
- **Speech models on our own servers**: no per-minute cost, and applicants' voices stay with us.
- **DBOS rather than a broker**: durable schedules in the database we already have.

## Evals

A simulated applicant (Claude Sonnet 5.5, playing a persona) talks to the real agent. Each conversation is checked for the right outcome, the recorded fields and rule breaks, and a judge model scores the tone. Last full run, 23 scenarios × 3:

| Model | Right outcome | Fields right | Rule breaks | Tone (1–5) | Turn p50 / p95 | Cost / conversation |
|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | 69/69 | 333/339 | 0 | 4.1 | 2.2 s / 4.7 s | $0.0018 |

The six missed fields were one scenario whose expectations were out of date (all three runs); it's since fixed. One Spanglish run ended in the wrong language; code now decides the language, and a rerun of the affected scenarios passed 18/18.

The evals call real models and cost money, so they run on purpose, not in CI:

```bash
pnpm eval --scenarios spanglish,outside-area --repeat 3
```

## What I'd do differently, or next

- **A typed "delete my data" only opts out.** Erasure happens through the button in the chat; the agent should offer or trigger it too.
- **The FAQ is keyword matching**, fine for a dozen topics. A larger knowledge base would move to retrieval (RAG) behind the same port.
- **Sofía doesn't offer interview slots.** Recruiters book interviews from the dashboard; the agent could offer slots to qualified applicants.
- **No sentiment detection.** Frustration shows up only as abuse or a request for a person.
- **WhatsApp needs turns as DBOS workflows**, so the webhook can answer at once (designed in architecture §7, not built).
- **Voice needs real recordings.** It was measured on synthetic voices; real applicants' audio, with consent, should join the evals.
- **`piper-tts` is GPL-3.0.** Fine as a service we run; it needs a legal review, or a permissive engine, before the code goes to a client.
- **Not built:** production cost tracking, per-turn tracing, and an ATS integration.

## Develop

After changing an API endpoint, regenerate the web app's typed client:

```bash
pnpm gen:api-types
```

Lint (Biome, ruff, import-linter), type checks (ty, TypeScript 7) and tests (pytest, Vitest):

```bash
pnpm check
```

After pulling new migrations:

```bash
pnpm db:migrate
```

```
api/     FastAPI + SQLModel + PydanticAI + DBOS, hexagonal + DDD (docs/architecture.md §3.7)
web/     React 19 + TypeScript 7 + Vite + Tailwind 4 + TanStack Query
docs/    process design, architecture, sample conversations
```
