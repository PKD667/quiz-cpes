# quiz-cpes

Study quiz for the ENS CPES courses. Course PDFs become small topic files (`topics/`); questions about a
topic are generated on demand by a USI model through the fleet AI router, validated, cached, and served
to a small React app with LaTeX and figures.

- Design: [ARCHITECTURE.md](ARCHITECTURE.md)
- Turning the ENS folder into topic files (rerunnable whenever material changes): [pipeline/](pipeline/README.md)

## Run locally

Backend (stdlib Python, needs a chat model behind an OpenAI-compatible endpoint):

    QUIZ_TOPICS=topics QUIZ_AI_URL=http://<router> QUIZ_MODEL=<chat model name> \
    QUIZ_STATIC=dist QUIZ_DB=quiz.sqlite PORT=8787 python3 server/app.py

It refuses to start without `QUIZ_AI_URL` (or `USI_AI_URL`), `QUIZ_MODEL` or any topic file.

Front end: `npm install && npm run dev` (proxies `/quiz` to :8787) or `npm run build` for `dist/`.

## Tests

    python3 -m unittest server/test_app.py                     # backend: validation, sanitizer, cache, errors
    python3 server/fixtures/seed.py <topics dir> <db>         # worst-case LaTeX/SVG fixture questions
    python3 e2e/shots.py http://127.0.0.1:8787 shots           # real browser: assertions + screenshots

`server/fixtures/topics/ode.md` is a maths fixture topic for those tests, not course content.

## Grading free-text answers

Set `QUIZ_EMBED_MODEL` (and `QUIZ_EMBED_URL` if it is not the same router as `QUIZ_AI_URL`) to grade short answers by meaning.
Tune with `QUIZ_EMBED_OK` (default 0.84) and `QUIZ_EMBED_CLOSE` (0.70); measured on the fleet's `embed` model:
paraphrase 0.91, near miss 0.74, related concept 0.70, unrelated 0.56. Limits: embeddings cannot tell
near-opposites apart (mitose / méiose scores 0.71), so "almost" never counts as right, and the student can
still press "J'avais juste".

## Install (user unit)

`deploy/install.sh` copies the code and the published topics to `pkd@camarade:~/code/quiz-cpes`, builds the front end there,
and (re)starts `quiz-cpes.service` as a systemd user unit. Model, embedding model and context are set in the unit
(`QUIZ_MODEL=lfm3`, `QUIZ_EMBED_MODEL=embed`, `QUIZ_CTX=128000`). The home page sets the level (facile, moyen, difficile) and the series length; questions stream in as they are written. Logs: `ssh pkd@camarade journalctl --user -u quiz-cpes`.
