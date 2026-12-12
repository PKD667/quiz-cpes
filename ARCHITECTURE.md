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

`server/app.py` (stdlib Python): serves topic files and generates questions on demand through an
OpenAI-compatible endpoint (the fleet AI router, `USI_AI_URL`), validates them, caches them.

| Route | Purpose |
|---|---|
| `GET /quiz/topics` | course -> topic tree (title, concepts, pages, cached question count) |
| `GET /quiz/topics/{id}` | the study file ("fiche") |
| `POST /quiz/questions` `{topic, n, seen}` | questions the client has not seen; cached ones return at once |
| `POST /quiz/grade` `{topic, id, answer}` | free-text answer: whole-word text match first, otherwise cosine similarity of the router's embedding model (`QUIZ_EMBED_MODEL`; right at >= 0.84, "almost" at 0.70-0.84). Numbers in an accepted answer must appear in the student's answer (embeddings blur 5 and 0.5). Falls back to text match if no embedding model is configured or it is down |
| `POST /quiz/verdict` `{items:[{topic,id,ok}]}` | 4-5 sentence paragraph in French on what to study, written by the chat model from the missed questions and their course quotes; own concurrency slot so it never waits behind generation; the UI has a plain fallback |

What a generated question must pass before anyone sees it (`validate`):

- **Grounded:** `evidence.quote` is a verbatim passage of the topic file (tolerant of bullets,
  page markers, `$`, doubled backslashes; strict on every word). This is the anti-hallucination check.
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

The quiz runs as a systemd **user unit of pkd** (`deploy/quiz-cpes.service`, installed by `deploy/install.sh`), not as a service in
the `servers` repo. On camarade it talks to the fleet router on `127.0.0.1:8081`: questions are written by the router's default chat
model `lfm3`, free-text answers are graded by its `embed` model. `/home` on camarade is NFS (root cannot write it), so the install
script logs in as `pkd@camarade`; the build runs there too.

The router runs `lfm3` with its full 128000-token context (servers repo, `services/llm/default.nix`: q8_0 KV cache, vision
projector on the CPU, 2981 MiB on the GTX 980). The window of fiche sent per call is still capped at 12000 characters so that
prefill (about 335 tok/s) stays short. At any context size the server:
- sends a window of the fiche (a random contiguous slice with its section heading), asks for at most 4 questions per call, and uses a
  short prompt (`USER_SMALL`) with a placeholder skeleton (the model copies worked examples);
- uses **grammar-constrained decoding**: llama.cpp (the router) turns a JSON schema into a grammar (`response_format: json_schema`),
  so the model cannot produce a malformed question. The schema (`schema_small`) fixes question 1..n's type by position (single,
  single, multiple, input), the exact number of right and wrong answers, length bounds, and makes `quote` an **enum of the real
  lines of its own slice of the window**: every evidence quote is verbatim by construction, the page comes from the chosen line,
  and two questions of a batch cannot quote the same line. The model writes quote, question, answer, wrong answers, explanation;
  the server (`expand`) shuffles the options and computes the indices, so it never counts indices;
- repairs `\frac` written with one backslash inside JSON (decoded as a form feed) and rejects non-Latin scripts, questions that need
  the fiche in front of the student ("cette section", "la fiche"), placeholder options ("Réponse 1"), and answers quoted in the question.

Measured on camarade (lfm3, same 5 topics): free-form JSON prompt 9 of 20 valid questions; constrained decoding 16 of 20. On 8
other topics 27 of 32. Cached questions are keyed by `PROMPT_VERSION` (now 2), so changing the generator purges them at start.
Remaining failures are the model's own slips (duplicate options, a correct option repeated in the question).

## Open decisions

1. **Who may read the fiches.** `GET /quiz/topics/{id}` returns condensed ENS course material to anyone who can reach the site
   (127.0.0.1:8787 today; nothing is exposed). Keep it behind the PAM gate / LAN before putting a vhost in front of it.
2. **A vhost / DNS name** is not wired (and the `servers` repo is deliberately untouched).

## Prompt A/B testing (`server/ab.py`)
`python3 server/ab.py out.json [variants] [n_topics]` runs named prompt variants (`VARIANTS` in `app.py`) on the same topics, seeds and
windows; questions are then scored blind by Haiku judges (clarity, correctness, distractors, depth, 1–5) — shuffled, variant hidden.
Results on lfm3 (4k context, 12 topics × 4 questions per variant, mean of the four scores): base 2.45, rules (long quality criteria
in the system prompt) 2.34, few-shot dialog 2.58–2.69, few-shot + a `fact` field written before the question 2.57–2.60, forced
question stems (grammar `pattern`) 2.45–2.47 (hurts clarity), hotter sampling 2.44. Valid questions out of 48: 41 / 37 / 33 / 41 / 43.
Default: `shots_fact` (best yield of well-rated questions). Prompt wording moves the mean by about 0.1–0.2 and depth stays near 1.7:
the ceiling is the 4B model with a 4k context, not the wording. Also added: reject questions that reuse 8 consecutive words of the quote.
