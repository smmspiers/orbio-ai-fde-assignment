# Phase 1 — Screening Process Design

**Client:** Grupo Sazón · **Role:** delivery driver · **Locations:** 45 across Spain and Mexico · **Volume:** ~1,000 applications/week

**60% don't answer calls** → asynchronous chat, answered when it suits them, with follow-ups when they go quiet. **80% of recruiter time goes on unqualified candidates** → knockouts first, automatic disqualification, and recruiters see only qualified candidates with a summary. Recruiters stop *screening* and start *deciding*.

## 1. Conversation stages

```mermaid
flowchart LR
  A[Consent] --> B{Area served?} --> C[Name] --> D{Licence?} --> E["Availability, schedule,<br/>experience, start date"] --> H{Recap OK?} -->|yes| Q[Qualified]
  A -->|no| X1[Close]
  B -->|no| X3[Out: area]
  D -->|no| X2[Out: licence]
  H -->|correction| H
```

- **Knockouts first:** location, then licence. Location goes first of all: it rules out the most people, and it settles whether they're in Spain or Mexico.
- **Several answers in one message** ("Soy Ana, tengo carnet y vivo en Vallecas") are all recorded, and answered questions are skipped.
- **Corrections** are accepted until the recap is confirmed; one that fails a knockout disqualifies.
- **Questions** (pay, vehicle, hours) are answered only from the approved FAQ, then the flow resumes. Anything else: "I'll pass that to the recruiter", and it goes in the summary.
- **At any point:** asking for a person escalates; asking to stop opts out.

## 2. Agent personality

- **Sofía, Grupo Sazón's automated assistant**, and she says so in the first message (AI in hiring is high-risk under the EU AI Act). Warm, quick and practical, like a friendly shift manager; never pushy, never promises the job.
- **Informal *tú*** in both countries, mirroring the candidate's words. Stays on the screening: no legal or immigration advice, no questions about age, nationality, health or family.
- **Country and language are separate**: either country may want English. *Language* follows what they write or say. *Country* picks her Spanish (*carnet, móvil* / *licencia de manejo, celular*) and voice: guessed from the job ad or time zone, then set by their location. No "which language?" question; people just switch.

## 3. Data fields and validation

| Field | Accepted | If unclear | Rule |
|---|---|---|---|
| City / zone | A served area; aliases, typos ("CDMX") | Ask for the nearest city | **Outside ⇒ out** |
| Full name | First name + surname | Ask for the surname | Required |
| Licence | Yes / no | "Expired" → clarify | **No ⇒ out** |
| Availability | Full-time, part-time, weekends | Offer the options | Required |
| Schedule | Morning, afternoon, evening, flexible | Offer the options | Required |
| Experience | Years (0 is fine), then apps | Over 30 years → confirm | Required |
| Start date | A date, from "en dos semanas"; not past | "Soon" → rough date | Required |

Each answer keeps the candidate's **exact words** and a **confidence**. **One clarification per field**, then the best reading is kept and flagged for the recruiter rather than looping the candidate.

## 4. Edge cases

| Situation | Handling |
|---|---|
| **Goes silent** | Nudges at 2 h and 24 h (not 21:00–09:00 their time), *abandoned* at 72 h with the stage recorded. A later message resumes. |
| **Switches language** | Reply in their latest message's language, or the one they ask for. Mixed ("I can start mañana") or one-word messages keep the current one: the AI says what a message is in, code decides. |
| **Answers by voice** | Handled like text. A spoken name is spelled back to check. |
| **Injection / abuse** | One redirect or calm warning; abuse then ends and is flagged. Outcomes live in code, so talk can't change them. |
| **Wants a person / stuck** | Escalate with the conversation so far. |
| **Wants data deleted** | "Delete my data", confirmed with BORRAR, erases answers and transcript (GDPR / LFPDPPP), keeping outcome, stage and timings. |

## 5. Outcomes

| Outcome | Candidate hears | Then |
|---|---|---|
| **Qualified** | Thanks after the recap; a recruiter will be in touch | Queue with summary and transcript; shortlist, interview or reject |
| **Disqualified** | The reason, kindly; "apply again once you have a licence" | Not sent to recruiters; counted |
| **Escalated** | "A colleague will reply here" | Flagged at the top of the queue |
| **Opted out / abandoned** | Confirmation / the nudges | No more messages; drop-off recorded |

## 6. Tone and length

Messaging, not email: **1–2 short sentences, one question each**; acknowledge, then ask; offer options ("¿Mañana, tarde, noche o flexible?"); at most one emoji. *"¡Hola! Soy Sofía, la asistente automática de Grupo Sazón, y en unos 3 minutos vemos tu solicitud de repartidor 👋 ¿Aceptas que guardemos tus respuestas?"*

**Open questions for the client:** a minimum age, vehicle or licence type? A waitlist for areas we don't serve? How soon do recruiters reply? (The closing message promises only that.)
