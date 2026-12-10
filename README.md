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
