# quiz-cpes

Study quiz for the ENS CPES courses. Course PDFs become small topic files (`topics/`). On the fleet,
free OpenRouter models generate questions from those fiches on demand; the app validates, caches and
streams them to a React UI with LaTeX and figures. Free-text answers go to the fleet's local Jev grader,
not to OpenRouter.

- Design: [ARCHITECTURE.md](ARCHITECTURE.md)
- Turning the ENS folder into topic files (rerunnable whenever material changes): [pipeline/](pipeline/README.md)

## Run locally

Backend (stdlib Python, needs a chat model behind an OpenAI-compatible endpoint):

    QUIZ_TOPICS=topics QUIZ_AI_URL=http://<router> QUIZ_MODEL=<chat model name> \
    QUIZ_STATIC=dist QUIZ_DB=quiz.sqlite PORT=8787 python3 server/app.py

It refuses to start without `QUIZ_AI_URL` (or `USI_AI_URL`), `QUIZ_MODEL` or any topic file.

Front end: `npm install && npm run dev` (proxies `/quiz` to :8787) or `npm run build` for `dist/`.

## Tests

    python3 -m unittest discover -s server                     # backend, including both provider contracts
    python3 server/fixtures/seed.py <topics dir> <db>         # worst-case LaTeX/SVG fixture questions
    python3 e2e/shots.py http://127.0.0.1:8787 shots           # real browser: assertions + screenshots

`server/fixtures/topics/ode.md` is a maths fixture topic for those tests, not course content.

## Grading free-text answers

`QUIZ_DECIDE_URL=http://192.168.1.103:8093` selects tnp's `usi.decide` service. Identical replies are
accepted locally; other replies are scored for completeness and compatibility. An unavailable service
is reported as such, with manual comparison as the fallback. Without `QUIZ_DECIDE_URL`, the legacy
`QUIZ_EMBED_MODEL` and text-only modes are still available for local development.

## Deploy (fleet)

1. In `servers`, deploy `usi.decide` on tnp and the quiz firewall on camarade. Confirm the decision API
   responds from camarade before updating the quiz. `usi.decide` is an internal endpoint, not a chat
   model or an nginx vhost.
2. Provision an OpenRouter key at `~/.config/quiz-cpes/openrouter-key` as `pkd@camarade`, mode `0600`.
   The user unit loads it as a systemd credential. Do not put the key in Git or environment listings.
3. After checking the firewall on camarade, run `QUIZ_FIREWALL_READY=1 deploy/install.sh` from this
   checkout. It requires the already-published `~/code/quiz-cpes/topics`,
   preserves the existing database and topics, builds with the fleet's pinned Node and `npm ci`, and
   restores the previous app and unit if the new health probe fails. `quiz-free.sqlite` keeps the
   new generator's cache separate from the old lfm3 cache.
4. On indus, `common/quiz.nix` serves the quiz publicly over HTTPS. On first deploy, after nginx is
   serving the HTTP challenge, run `systemctl start acme-order-renew-unsuspicious.science.service`.
   Renewal uses the normal ACME timer; DNS is administered separately. Verify with
   `python3 deploy/smoke.py` (add `--topic <id>` to exercise the model stack).

The runtime first requests bounded thinking with free model IDs and a zero price cap. If the provider
fails or returns no answer before any text is streamed, it retries without thinking. The existing
question validator still rejects unsupported quotes and malformed questions. Only topic material and
question-writing instructions go upstream; the end-of-series verdict goes to the local fleet lfm3.
Logs: `ssh pkd@camarade journalctl --user -u quiz-cpes`. For an app rollback, the installer prints
its backup directory (previous `dist`, `app.py` and user unit).

If camarade is offline, `deploy/failover.sh` can temporarily serve the built quiz on tnp with
an isolated cache and the same Jev grader. The tunnel and redirect affect only the quiz proxy;
HTTPS and DNS are unchanged. Before removing the failover, deploy the release on camarade and
verify its private `/quiz/health` from indus; then run `deploy/failover.sh stop`. The failover is
runtime-only and does not survive a reboot.
