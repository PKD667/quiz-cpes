# quiz-cpes architecture

Two halves that meet at one directory of files, `topics/`.

```
 BUILD (offline, per course update)                    RUNTIME (always on)
 ENS PDFs ──► render ──► see ──► plan ──► draft ──►     topics/*.md ──► quiz API ──► UI
 (camarade)   (camarade) free    free     free    │          ▲            │ USI AI router only
                         vision  text     text    ▼          │            ▼
                                        Haiku reviewers ─ accept ──┘   question sets (sqlite)
```

Only question generation runs on USI models. Everything in BUILD uses free OpenRouter
models in `pi` as workers and Haiku 5.5 subagents as the gate.

## Build

Unit of work is a **topic file**: one study topic, at most 10,000 tokens (target 6,000),
the only thing the quiz ever sees. A course document becomes 1..n topics.

| Stage | Who | In → out |
|---|---|---|
| `ens2graph.py` | camarade, deterministic | course tree → `graph/` skeleton (browsable index, provenance) |
| `render.py` | camarade, deterministic | PDF → `build/<doc>/text/pNNN.txt`, `pages/pNNN.jpg` for *visual* pages |
| `driver.py see` | free vision models, in `pi` | visual page images (3 per call) → `see/pNNN.md` |
| `driver.py plan` | free 1M-context text model | merged text + figure descriptions → contiguous page ranges, one concept each |
| `driver.py draft` | free text model | one range → fiche: à retenir / définitions / faits & chiffres / schémas / pièges |
| `driver.py queue` | deterministic | one review task per draft |
| **Haiku reviewers** | Haiku 5.5 subagents | draft + source text + page images → `verdict.json` |
| `driver.py apply` | deterministic | accept → `topics/`; revise → redraft with the reviewer's issues (max 2); else quarantine |
| `driver.py check` | deterministic | every file ≤ 10k tokens, has a reviewer, has the required sections |

Rules the design enforces rather than hopes for:

- **No self-grading.** A worker never judges its own output; only a verdict file written by a
  separate reviewer moves a draft to `topics/`.
- **Reviewers look at the images.** Free vision models disagree on chart readings (measured on
  the first slide tried), so the reviewer opens the page JPEG and checks every figure claim.
  A number in the draft that is not in the source text or the page image is a rejection.
- **Free tiers are flaky, so every model call goes through one ladder**: rotate the starting
  model per call, move on at a 429 / timeout / empty answer / failed format check, back off,
  and after the ladder is exhausted fail loudly. Re-running resumes: outputs that exist are skipped.
- **Visual detection** ignores template images that repeat across a deck; a page is visual if
  its text is thin, non-template images cover >6% of it, or it has >40 vector drawings.
- Token counts are an estimate (3.2 chars/token for French). `check` says so and keeps a margin.
- Credentials stay on the Mac: camarade does the CPU work (render), the Mac only makes API calls.

Enrichment, added after topics exist (one more deterministic pass, no new model call):
concept index across topics, `prereqs`/`related` links where concept names match across
courses, and `exam:` pointers to past-exam questions found in the annales documents.

## Runtime

`server/` (Python, small): serves topics, generates questions on demand through the fleet AI
router (`USI_AI_URL`, injected by `usi.deployments`), caches them.

| Route | Purpose |
|---|---|
| `GET /quiz/topics` | course → topic tree with title, concepts, size, question counts |
| `GET /quiz/topics/{id}` | the fiche (for "re-read before answering") |
| `POST /quiz/questions` `{topic, n, kinds}` | generated + validated question set |

Question generation contract: the model gets one topic file and must return JSON questions
(`single | multiple | input`) each with an `evidence` quote and page. The server **rejects any
question whose evidence quote is not a verbatim substring of the topic file**, that is the
anti-hallucination check; and rejects shape errors (answer not among options, etc.).
Accepted sets are cached by (topic file hash, prompt version), so a course update invalidates
exactly the topics that changed.

## UI

Topic browser (course → topic) instead of "random file"; modes: one topic, one course, mixed;
spaced-repetition (Leitner boxes) kept in the browser; after each answer show the evidence quote
and a link to the fiche; keyboard-first; French. No accounts: progress is local.
