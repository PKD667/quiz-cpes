# quiz-cpes architecture

Two halves that meet at one directory of files, `topics/`.

```
 BUILD (offline, per course update)                    RUNTIME (always on)
 ENS PDFs ──► render ──► see ──► plan ──► draft ──►     topics/*.md ──► quiz API ──► UI
 (camarade)   (camarade) free    free     free    │          ▲            │ free OpenRouter for questions
                         vision  text     text    ▼          │            ▼
                                        Haiku reviewers ─ accept ──┘   question sets (sqlite)
```

The build pipeline uses free OpenRouter models in `pi` as workers and independent reviews as
its publication gate. At runtime, student answers go only to `usi.decide` on tnp, and the study
summary goes to the fleet's local chat model.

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

`server/app.py` (stdlib Python): serves topic files and generates questions on demand through an
OpenAI-compatible endpoint, validates them, and caches them. The fleet uses explicit free OpenRouter
routes; a developer can instead use the local chat router.

| Route | Purpose |
|---|---|
| `GET /quiz/topics` | course -> topic tree (title, concepts, pages, cached question count) |
| `GET /quiz/topics/{id}` | the study file ("fiche") |
| `POST /quiz/questions` `{topic, n, seen}` | questions the client has not seen; cached ones return at once |
| `POST /quiz/grade` `{topic, id, answer}` | free text: normalized equality, else tnp `/v1/decide`. Correct requires both completeness ≥ 0.94 and compatibility ≥ 0.62; compatible but incomplete is partial. An unavailable scorer gives an explicit manual-check message. Choice questions are scored in code. |
| `POST /quiz/verdict` `{items:[{topic,id,ok}]}` | 4-5 sentence paragraph in French on what to study, written by the chat model from the missed questions and their course quotes; own concurrency slot so it never waits behind generation; the UI has a plain fallback |

What a generated question must pass before anyone sees it (`validate`):

- **Grounded:** `evidence.quote` is a verbatim passage of the topic file (tolerant of bullets,
  page markers, `$`, doubled backslashes; strict on every word). This is the anti-hallucination check.
- **About the course, not a document:** a question on an exam's or exercise's organisation (points, question or exercise
  numbers, instructions, duration) is refused, and so is evidence from such a line; those lines are never offered for citing.
- **Material is shown:** a question about one study, experiment, data set or figure carries `context`, 1-3 verbatim lines of the
  fiche that present it, shown above the question as "Document". The context may not contain the cited evidence or the right
  answer. A question whose only evidence is a figure line (a `Schémas` bullet, "Figure N", "Tableau N") without context or
  figure is refused: it would test a caption. Fiches made only of an exam statement therefore give few or no questions.
- **Judged by a second call:** on the OpenRouter route, after a batch is written and validated, one more request (a call that
  did not write the questions) classifies each question: notion, reasoning, logistics, citation, exercise data, figure
  reading, software interface, illustrative example; and says whether the answer is correct and the question clear. Only
  notion/reasoning questions that are correct and clear are cached and served; no verdict means no question. Measured
  against Haiku verdicts on 80 questions: 83% of served questions are real course questions (71% without the judge), 80% kept.
  The cost is one request per batch, and questions now appear when the whole batch is judged, not one by one.
- **Overnight bank:** the cache can be pre-filled with questions judged offline by Haiku reviewers (pipeline/BANK.md
  describes the reviewed bank); they are inserted with the same version and level keys and re-validated on insert.
- **Knowledge, not data:** the test for every question is whether a student who learned the course, possibly from
  another teacher's notes, can answer it with no document open. The cached bank was checked by agents taking the quiz
  blind (they see only what the UI shows, answer, then see the key), twice, independently; a question flagged
  "specific data" or "bad" by either pass is dropped. On 2026-12-14 this removed 202 of 990 (pass 1: 139, pass 2: 63
  more). The live judge prompt carries the same test.
- **Coverage:** `GET /quiz/coverage` reports, per fiche, per course and overall, the share of knowledge lines (lines a
  question may cite, without figure captions) cited by at least one cached question, and how many fiches have any
  question or a full series (>= 5). To raise it, writer agents are given each fiche's uncovered lines; their questions
  pass `validate()` and the same two blind passes before they are loaded (2026-12-14: 8% -> 27%, 1719 of 1849 kept).
- **No repeats:** the cache keeps one question per primary evidence line of a fiche, and a series skips a question that
  asks the same thing as one already in it (`same_question`: the shorter prompt's content words all in the longer, or
  mostly and with the same answer; a distinct term such as transition / transversion keeps two questions apart).
- **Bilan:** written by the local model (student results never go to OpenRouter); if it fails or copies its
  instructions back, the server writes it itself: the score and the fiches and pages to reread.
- **Well-formed:** types `single | multiple | input`, 3-6 distinct options, valid integer answer indices,
  bounded lengths, and no correct option copied into the question statement.
- **Figures:** optional inline SVG, kept only if the question refers to it, whitelist-sanitized
  (no script/style/links, numeric attributes, ids namespaced); a bad figure rejects the question.
- Maths: LaTeX in `$...$` / `$$...$$` everywhere, rendered client-side by KaTeX (`trust:false`).

Serving: cached questions never wait for a running generation; a background top-up keeps the pool
ahead of the student. One generation at a time per GPU (semaphore), per-topic locks with timeouts,
per-client rate limit, bounded connections, request-size and read timeouts, a strict CSP, generic
French error messages (details go to the log). Cache is keyed by topic-file hash, so a course update
invalidates exactly the topics that changed; stale rows are purged at start.

## UI

French, keyboard-first, light/dark. Topic browser grouped by course with per-topic progress and
"Nouveau / Continuer"; "Réviser" (spaced repetition, Leitner boxes kept in the browser) and "Reprendre"
shortcuts; one question at a time with a progress bar, explicit check marks (✓/✗, never colour alone),
partial-credit feedback on multiple answers, the evidence quote in the course shown after each answer
with a link to the fiche, and an end-of-series recap of the missed questions. No accounts.

## Tests

| Layer | Where | What |
|---|---|---|
| Backend | `server/test_app.py` (33) | validation, sanitizer bypass attempts, caching, non-blocking serving, hostile requests, rate limit |
| Browser | `e2e/shots.py` (123 assertions x 3 viewports/themes) | LaTeX + figure rendering, keyboard flow, French text, no off-origin request, no console error, screenshots |
| Review | Haiku subagents | content review of every topic; visual, accessibility and security review of the site |

## Running it

The quiz runs as a systemd **user unit of pkd** on camarade; indus is its only incoming LAN client and
terminates TLS without a login gate. The installer builds the UI as `pkd`, because `/home` is NFS. Questions use
free OpenRouter routes with bounded thinking and a zero price cap. The quiz uses tnp’s Jev v4
`/v1/decide` for grading and camarade's `lfm3` for the end-of-series study note.

What the model is given for one generation:
- the **whole fiche** (they are under 10k tokens), its course name and concepts;
- the **number** of questions (3, 5 or 8 per series) and the **level** (`facile`, `moyen`, `difficile`) with its definition;
- three **worked examples** written for that level, one per question type, on a subject that is in no course;

The local llama.cpp route constrains generation with a JSON schema. The hosted route requests an
ordinary JSON object for portability across providers and checks the output with the same validator.
The model writes the question first and cites 1 to 3 supporting lines (`cite_after`). The server
shuffles choices and removes repeats. `QUIZ_FREEFORM=1` selects the figure-capable prompt.

**Streaming**: `POST /quiz/questions` answers in NDJSON. The server reads the model's reply as it is written, cuts out each
question object as soon as it closes, validates and caches it, and sends it on. Generation runs in a job per (topic, level) that
outlives the request; other readers follow the same job.

Cached questions are keyed by `PROMPT_VERSION` and level.

## Access

The quiz and its condensed course fiches are public; upstream course PDFs are not served. Nginx
limits question-generation requests globally to protect the free model quota. DNS for
`unsuspicious.science` is managed separately. The reviewed question bank is an offline pipeline,
not the source of live questions.

## Prompt A/B testing (`server/ab.py`)
`python3 server/ab.py out.json [variants] [n_topics]` runs named prompt variants (`VARIANTS` in `app.py`) on the same topics, seeds and
windows; questions are then scored blind by Haiku judges (clarity, correctness, distractors, depth, 1–5) — shuffled, variant hidden.
Results on lfm3 (4k context, 12 topics × 4 questions per variant, mean of the four scores): base 2.45, rules (long quality criteria
in the system prompt) 2.34, few-shot dialog 2.58–2.69, few-shot + a `fact` field written before the question 2.57–2.60, forced
question stems (grammar `pattern`) 2.45–2.47 (hurts clarity), hotter sampling 2.44. Valid questions out of 48: 41 / 37 / 33 / 41 / 43.
Default then: `shots_fact`. Prompt wording moves the mean by about 0.1–0.2 and depth stays near 1.7:
the ceiling is the 4B model with a 4k context, not the wording. Also added: reject questions that reuse 8 consecutive words of the quote.

Later round, whole fiche in the prompt, three examples per level (12 topics x 4 questions; valid of 48 / mean / depth):
one line chosen first 42 / 2.63 / 1.79; 2-3 linked lines 43 / 2.65 / 1.93; question first then cite 44 / 2.66 / 1.93 (default);
two passes (draft, then refine) 28 / 2.25 / 1.96, removed: the second pass damages drafts from a model this small.

## Runtime cost, measured (2026-12-15)

`python3.14 e2e/bench.py https://unsuspicious.science --reps 4` from a Mac in France, over HTTPS through indus to the tnp
failover, before and after. The "after" figures are the same script on the same code on 127.0.0.1 (server cost only; the
network share is the "before" minus them) until the new build is deployed.

| request | before (public) | after (local server) | what changed |
|---|---|---|---|
| `GET` main JS bundle | 427 kB, 838 ms | 131 kB gzip, 11 ms server | gzip, kept per file and mtime |
| `GET /quiz/topics` | 210 kB, 604 ms | 57 kB gzip, ETag, 304 when unchanged | gzip; body built once per change of topics or cache |
| `GET /quiz/coverage` | 1 223 ms every time | 11 ms (first call 0.8 s) | cached on (topics revision, cache version) |
| `POST /quiz/verdict` (bilan) | 10 819 ms, and the model's text was discarded each time seen | 56 ms without the model; about 1 s median (p90 2.3 s, max 3.6 s) with it | the model writes one sentence by few-shot completion and code checks it; `QUIZ_BILAN_MODEL=0` switches it off |
| `POST /quiz/grade`, a non-answer | 3 980 ms median (worst 7 263) | 10 ms | "je ne sais pas", "?", empty: wrong without the grader; same answer twice: judged once |
| first free-text grade of a session | cold model load, up to 20 s | not measured | `POST /quiz/warm` when a series holds a free-text question, at most every 45 s |

The bilan, and what Baguettotron can do. The quiz server no longer uses lfm3: the bilan goes to Baguettotron on tnp
(`QUIZ_AI_URL`, `QUIZ_MODEL=baguettotron`). It is a 321M-parameter model. As a chat it copies the instruction back and runs to
the token limit (10-11 s, 500 tokens); that is why every bilan since 14 Dec fell back to the server-written text (3 of 3 in the
failover log). As a few-shot completion (`/v1/completions`, temperature 0, 90 tokens, stop at the newline) it answers in about 1 s
but continues the examples rather than the student's facts. The server therefore writes the score and, when no sentence from the
model passes `bilan_ok`, the rest too: fiches worst first with the number missed, pages and the fiche notions the missed questions
were about (heuristic: the concept sharing most words with the question and its evidence line; none named when nothing is shared,
158 of 2 501 questions). `bilan_ok` keeps the model's sentence only if every number is a page or number of the missed questions,
every content word comes from them, and nothing repeats. Measured on 50 simulated sessions of 1-3 fiches (`e2e/bilan_eval.py 50`, 41 with at
least one miss; the other 9 were all right and need no model): the shots written as full sentences 1 kept, 40 refused; the shots
reduced to "Revoir <the facts>" 3 kept, 38 refused, the kept ones being "Revoir géom_boxplot (…)" and the like. In practice the
bilan is the code-written one; the model call costs about 1 s for a few percent of bilans. A larger model on tnp, or a grammar that
forces the sentence to be built from the facts, would change that; neither is done.

Not changed, and why: question retrieval from the cache is already 15 ms of server time; what a student waits for there is the
network. A series that outruns the cache still waits for the free OpenRouter models, which is outside this code.

## Fiches that do not come from the teacher's slides

The UE plan lists six CMs; the ENS folder holds the slides of three (ADN, Immunologie, Biotechnologie). Virologie, Cancérologie
and Bactériologie, and the vaccine part, are covered by `pipeline/manual.py` from the draft revision manual (`~/ENS/Santé commune 1
- Manuel de révision.pdf`), which is AI-written and unreviewed. Those fiches carry `origin:` in their front matter and
"Manuel de révision (brouillon non relu)" as their source. The references the manual cites were checked to exist (Crossref);
their content could mostly not be read by the checker, so a claim of the manual is not thereby confirmed.

## Random questions on a whole class

`POST /quiz/questions {"course": "<course id>", "n": 5, "seen": [...], "revisit": [...]}` draws a series from the questions already cached
for every fiche of the course; it generates nothing (a fiche without cache contributes nothing until someone opens it). `pick_series`
takes, in order: the notions the student just missed, under another angle than the one missed; fiches not yet in the series;
notions not yet in it; angles not yet in it. Over 300 shuffled candidates, a series costs 35-57 ms on the three priority courses
(`pick_series` on the merged cache of 3 683 questions, python3.14, Mac x86_64); the first version re-tokenised every candidate
and took 474 ms, `stems` is now cached and the word-by-word duplicate test runs only for the best-ranked candidates.
Each streamed question carries `topic` (its fiche id) and `fiche` (its title), so grading, the bilan and the saved cards are unchanged.
The home page has a "Questions au hasard sur toute la classe" button in every course (`#/c/<course>/<title>`).

