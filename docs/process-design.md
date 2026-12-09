# Phase 1 — Screening Process Design

**Client:** Grupo Sazón · **Role:** delivery driver · **Locations:** 45 across Spain and Mexico · **Volume:** ~1,000 applications/week

## Why this design

| Client problem | Design response |
|---|---|
| 60% of candidates don't answer calls | Screening is **asynchronous chat**. The candidate answers when it suits them, and silence triggers timed follow-ups. |
| 80% of recruiter time goes to unqualified candidates | **Knockout questions come first**, disqualification is automatic, and recruiters only see qualified candidates, each with a summary. |

The goal: recruiters stop *screening* and start *deciding*.

## 1. Conversation stages

```mermaid
flowchart TD
  A[1 · Greeting + consent] -->|declines| X1[Close: no data kept]
  A -->|accepts| B[2 · Name]
  B --> C{3 · Driver's licence?}
  C -->|no / not yet| X2[Disqualified: licence]
  C -->|yes| D{4 · City / zone in service area?}
  D -->|no| X3[Disqualified: area · offer waitlist]
  D -->|yes| E[5 · Availability → schedule]
  E --> F[6 · Delivery experience]
  F --> G[7 · Start date]
  G --> H{8 · Recap: is this right?}
  H -->|correction| H
  H -->|confirmed| Q[Qualified → recruiter queue]
```

**Branching rules**
- **Knockouts first** (licence, then location), so nobody spends five minutes answering questions only to be turned away at the end.
- **The candidate may answer several things at once** ("Soy Ana, tengo carnet y vivo en Vallecas"). The agent records everything valid and skips questions already answered.
- **Corrections are allowed until the recap is confirmed.** A correction that fails a knockout (e.g. "actually my licence is expired") disqualifies.
- **Questions from the candidate** (pay, vehicle, hours) are answered from the approved FAQ, and then the agent returns to the current question. If the answer isn't in the FAQ: "I'll pass that to the recruiter", and the question is noted for them.
- **At any point:** asking for a human → *escalate*; asking to stop or to delete their data → *opt out*.

## 2. Agent personality

- **Who:** "Sofía, the Grupo Sazón recruiting assistant". It **always identifies as an automated assistant** in the first message (transparency; AI used in hiring is high-risk under the EU AI Act).
- **Character:** warm, quick and practical, like a friendly shift manager. Encouraging but never pushy, and never makes promises about getting the job.
- **Register:** informal *tú* in both countries. Regional vocabulary is understood (*carnet* / *licencia*, *CDMX* / *DF*), and the agent mirrors the candidate's words when it reasonably can.
- **Boundaries:** stays on the screening. Politely refuses unrelated topics, never gives legal or immigration advice, and never asks about protected characteristics (age, nationality, health, family).

## 3. Data fields and validation

| # | Field | Accepted values / normalisation | Invalid or ambiguous → | Outcome rule |
|---|---|---|---|---|
| 1 | Full name | First name + at least one surname; kept as written | "Just Ana?" → ask once for a surname, then accept | Required |
| 2 | Driver's licence | Yes / No | "Getting it next month", "expired" → clarify once | **No ⇒ disqualify** |
| 3 | City / zone | Matched to the configured service areas (aliases + fuzzy matching: "CDMX" = Ciudad de México) | Unknown place → ask for the nearest city or neighbourhood | **Outside the area ⇒ disqualify** |
| 4 | Availability | One or more of: full-time, part-time, weekends | "Whenever" → offer the three options | Required |
| 5 | Preferred schedule | One or more of: morning, afternoon, evening, flexible | "Depends" → offer the options | Required |
| 6 | Delivery experience | Years (≥ 0) + platforms (Glovo, Uber Eats, Rappi, DiDi Food, Just Eat…); "none" is valid | "A while" → ask for an approximate number of years | Required (0 is fine) |
| 7 | Start date | A specific date, parsed from relative phrases ("next Monday", "en dos semanas"); must not be in the past | "Soon" → ask for a rough date | Required |

Every answer is stored with the candidate's **exact words** and a **confidence** level, so recruiters can see what was actually said. **One clarification per field.** If the second answer is still unclear, the best interpretation is kept and flagged as *low confidence* for the recruiter, rather than looping the candidate.

## 4. Edge cases

| Situation | Handling |
|---|---|
| **Stops responding** | Nudge after **2 h**, then **24 h** (a short, friendly reminder of the current question). After **72 h** the screening is marked *abandoned*, with the stage reached recorded for drop-off analytics. No nudges during quiet hours (21:00–09:00 local time). On WhatsApp, nudges outside the 24 h window must use pre-approved template messages. |
| **Invalid / ambiguous answer** | Explain briefly and re-ask with examples or options. One retry, then low-confidence acceptance (section 3). Never "That's wrong." |
| **Switches language (ES ↔ EN)** | Always reply in the language of the candidate's latest message. Mixed Spanglish gets a reply in the dominant language. The language used is recorded for the recruiter. |
| **Corrects an earlier answer** | Update it and confirm ("Got it, Valencia instead of Madrid"), then continue. |
| **Off-topic / prompt injection** | One polite redirect to the current question. The agent cannot change rules or outcomes: a deterministic state machine owns them, not the AI. |
| **Abusive messages** | One calm warning. If it continues, end the conversation and flag it. |
| **Asks for a human / is confused repeatedly** | Escalate to a recruiter with the conversation so far. |
| **Asks to delete their data** | Confirm, end the screening and erase personal data (GDPR / LFPDPPP). |

## 5. Outcomes

| Outcome | What the candidate hears | What happens next |
|---|---|---|
| **Qualified** | Thanks, a recap, a realistic next step ("A recruiter from Madrid Centro will contact you within 2 working days"). | Appears in the recruiter queue with a summary, answers and the transcript. *(Bonus: the agent offers interview slots directly.)* |
| **Disqualified: licence** | A kind, specific reason. "You're welcome to apply again once you have your licence." | Not sent to recruiters. Counted in analytics. |
| **Disqualified: area** | "We don't deliver in your area yet." Offer to be told when a location opens nearby. | Waitlist entry, if they agree. |
| **Abandoned** | — (the nudges were the last messages) | Drop-off stage recorded. A new message from the candidate resumes the screening. |
| **Escalated** | "I'm passing you to a colleague who'll reply here." | Flagged at the top of the recruiter queue. |
| **Opted out** | Confirmation that their data has been deleted. | Data erased. |

## 6. Message tone and length

This is messaging, not email:
- **1–2 short sentences per message, and one question per message.** Under about 300 characters.
- **Answer, then ask.** Acknowledge what the candidate said in a few words, then ask the next question.
- **Options make answering easy:** "¿Mañana, tarde, noche o flexible?"
- **Emoji:** at most one, and not in every message.
- **No jargon, no forms.** Never "Please provide your full legal name."

> **Example (ES):** *¡Hola! Soy Sofía, la asistente automática de reclutamiento de Grupo Sazón 👋 Te haré unas preguntas rápidas (unos 3 min) para el puesto de repartidor. Antes, ¿aceptas que guardemos tus respuestas para tu candidatura? [enlace a privacidad]*

## 7. Open questions for the client

1. Is there a minimum age or vehicle requirement (own moto / bike)? Neither is in the brief.
2. Should licence type matter (car vs. motorcycle)?
3. Should out-of-area candidates go on a waitlist, and does it need to be per city?
4. How quickly do recruiters commit to contacting qualified candidates? The closing message should promise only what they can deliver.
