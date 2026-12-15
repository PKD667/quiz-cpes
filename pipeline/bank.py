#!/usr/bin/env python3
"""The question bank: atoms written from numbered fiche lines, reviewed by someone else, then loaded.

  lines   number the lines of each fiche                      build/bank/in/<topic>.json
  free    free OpenRouter models (pi) write atoms per notion  build/bank/atoms/<topic>.free-NN.json
          (Claude subagents write <topic>.haiku.json themselves: BANK.md)
  check   format-check and merge all atoms, report coverage   build/bank/todo/<topic>.json
  load    keep what the reviewer accepted                     build/bank/bank.sqlite

An atom is one question with its correct answer(s), spare wrong answers and the fiche lines it rests on; the screen
component (single, multiple, free text) is composed from it later. --only is a regex on "<course>/<topic id>"."""
import argparse, collections, hashlib, json, random, re, sqlite3, sys, time, unicodedata, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import driver as D

BANK = Path("build/bank")
PER_NOTION = 10          # fiche lines shown to a writer at once
# question writing: free OpenRouter models, ranked by `bank.py test` and a blind review
# the two that passed blind review best (13-12 test: 95% and 92%; the 550B one: 63%)
MODELS = ["meta/muse-ember-1.1:free", "nvidia/nemotron-3.5-super-vl:free"]

PROMPT = """Tu écris une banque de questions d'examen pour des étudiants (CPES, ENS), en français, à partir de lignes \
numérotées d'une fiche de cours (sujet : {title}). Couvre TOUTES les lignes : chaque fait, définition, chiffre, mécanisme \
de chaque ligne doit être testé par au moins une question ; vise 2 à 3 questions par ligne riche, de difficultés différentes.
Chaque question : se comprend seule (sans « la fiche », « le cours », « la page », « le schéma ») ; une réponse indiscutable \
d'après les lignes ; des réponses fausses plausibles (vraies confusions d'étudiant), de même forme que la bonne. Formules \
en LaTeX entre $.
Réponds par UN SEUL JSON, sans rien autour :
{{"atoms":[{{"lines":[3],"level":1,"q":"...","answers":["bonne réponse"],"wrong":["...","...","...","..."],"why":"..."}}]}}
level : 1 restituer, 2 comprendre ou appliquer, 3 relier plusieurs faits ou raisonner sur un cas. "answers" : 1 à 3 \
réponses toutes correctes. "wrong" : 3 à 5 réponses toutes fausses. "lines" : les numéros des lignes qui justifient.

Lignes :
{lines}"""


def fiches(only):
    for f in sorted(Path("topics").glob("*/*.md")):
        key = f"{f.parent.name}/{f.stem}"
        if not only or re.search(only, key):
            yield f.stem, f.read_text()


def numbered(text):
    """[{n, section, text}] for every content line of a fiche."""
    body, section, out = text.split("---", 2)[-1], "", []
    for line in body.split("\n"):
        s = line.strip()
        if s.startswith("#"):
            section = s.lstrip("# ")
        elif len(s) > 25:
            out.append(dict(n=len(out) + 1, section=section, text=s.lstrip("-*• ")))
    return out


def title(text):
    return (re.search(r'(?m)^title: "(.*)"$', text) or [None, ""])[1]


def key(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if c.isalnum())


def problem(a, n_lines):
    try:
        q, ans, wrong = a["q"].strip(), [x.strip() for x in a["answers"]], [x.strip() for x in a["wrong"]]
        if len(q) < 15 or not (1 <= len(ans) <= 4) or not (3 <= len(wrong) <= 6) or not all(ans + wrong):
            return "shape"
        if a["level"] not in (1, 2, 3) or not a["lines"] or any(not (isinstance(i, int) and 1 <= i <= n_lines) for i in a["lines"]):
            return "level or lines"
        if len({key(x) for x in ans + wrong}) != len(ans + wrong):
            return "duplicate options"
        if re.search(r"(?i)\b(la fiche|le cours|cette page|la page|le schéma|la diapo|ci-dessus)\b", q):
            return "needs the fiche"
        if any(x.replace("\\$", "").count("$") % 2 for x in [q, *ans, *wrong]):
            return "unbalanced maths"
    except (KeyError, TypeError, AttributeError):
        return "shape"


def cmd_lines(a):
    (BANK / "in").mkdir(parents=True, exist_ok=True)
    for tid, text in fiches(a.only):
        D.write(BANK / "in" / f"{tid}.json", json.dumps(dict(topic=tid, title=title(text), lines=numbered(text)), ensure_ascii=False, indent=1))
        print(tid, len(numbered(text)), "lines")


def cmd_free(a):
    (BANK / "atoms").mkdir(parents=True, exist_ok=True)
    jobs = []
    for tid, text in fiches(a.only):
        ls = numbered(text)
        for k in range(0, len(ls), PER_NOTION):
            out = BANK / "atoms" / f"{tid}.free-{k // PER_NOTION:02d}.json"
            if not out.exists():
                jobs.append((out, title(text), ls[k:k + PER_NOTION]))

    def one(job):
        out, t, ls = job
        def check(o):
            try:
                return None if D.first_json(o)["atoms"] else "no atoms"
            except Exception as e:
                return f"bad json: {e}"
        try:
            model, raw = D.ladder(MODELS, PROMPT.format(title=t, lines="\n".join(f"{x['n']}. [{x['section']}] {x['text']}" for x in ls)), check=check)
        except RuntimeError as e:
            D.fail(f"atoms {out.name}", e); return
        D.write(out, json.dumps(dict(model=model, atoms=D.first_json(raw)["atoms"]), ensure_ascii=False, indent=1))
        print(out.name, len(D.first_json(raw)["atoms"]), model, flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(one, jobs))


def free_models():
    with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=40) as r:
        ids = [m["id"] for m in json.load(r)["data"] if m["id"].endswith(":free")]
    return sorted(i for i in ids if not i.startswith("~"))         # "~x-latest" is an alias of a listed model


def slug(model):
    return re.sub(r"[^a-z0-9]+", "-", model.split("/")[-1].removesuffix(":free").lower())


def cmd_test(a):
    """Every free model, alone (no fallback), on the same first chunks of the selected topics."""
    (BANK / "atoms").mkdir(parents=True, exist_ok=True)
    jobs = [(tid, title(text), k // PER_NOTION, numbered(text)[k:k + PER_NOTION])
            for tid, text in fiches(a.only) for k in range(0, a.chunks * PER_NOTION, PER_NOTION) if numbered(text)[k:k + PER_NOTION]]

    def one(model):
        log, limited = [], 0
        for tid, t, n, ls in jobs:
            out = BANK / "atoms" / f"{tid}.{slug(model)}-{n:02d}.json"
            if out.exists():
                continue
            t0 = time.time()
            try:
                raw = D.pi(model, PROMPT.format(title=t, lines="\n".join(f"{x['n']}. [{x['section']}] {x['text']}" for x in ls)), timeout=300)
                atoms = D.first_json(raw)["atoms"]
                D.write(out, json.dumps(dict(model=model, atoms=atoms), ensure_ascii=False, indent=1))
                log.append(dict(chunk=out.name, ok=True, n=len(atoms), secs=round(time.time() - t0)))
                limited = 0
            except (D.Limited, ValueError, KeyError, TypeError) as e:
                log.append(dict(chunk=out.name, ok=False, error=str(e)[:200], secs=round(time.time() - t0)))
                limited += 1
            print(model, log[-1], flush=True)
            if limited >= 3:
                print(model, "given up after 3 failures in a row", flush=True); break
        return model, log

    models = free_models()
    print(len(models), "free models,", len(jobs), "chunks each", flush=True)
    with ThreadPoolExecutor(len(models)) as ex:
        res = dict(ex.map(one, models))
    D.write(BANK / "model-test.json", json.dumps(res, ensure_ascii=False, indent=1))
    for m, log in res.items():
        print(f"{m}: {sum(x['ok'] for x in log)}/{len(log)} chunks, {sum(x.get('n', 0) for x in log)} atoms")


def cmd_check(a):
    (BANK / "todo").mkdir(parents=True, exist_ok=True)
    total = collections.Counter()
    for tid, text in fiches(a.only):
        files = sorted((BANK / "atoms").glob(f"{tid}.*.json"))
        if not files:
            continue
        ls, seen, good, covered = numbered(text), set(), [], set()
        for f in files:
            try:
                j = json.loads(f.read_text())
                atoms, model = j["atoms"], j.get("model", "haiku")
            except (ValueError, KeyError, TypeError) as e:
                D.fail(f"read {f.name}", e); continue
            for x in atoms:
                err = problem(x, len(ls))
                if not err and key(x["q"]) in seen:
                    err = "same question"
                if err:
                    total[err] += 1; continue
                seen.add(key(x["q"])); covered.update(x["lines"])
                good.append(dict(id=hashlib.sha256((tid + key(x["q"])).encode()).hexdigest()[:12], model=model,
                                 **{k: x.get(k) for k in ("lines", "level", "q", "answers", "wrong", "why")}))
        random.Random(tid).shuffle(good)
        D.write(BANK / "todo" / f"{tid}.authors", json.dumps({g["id"]: g["model"] for g in good}))
        D.write(BANK / "todo" / f"{tid}.json", json.dumps(dict(topic=tid, lines=ls, atoms=[{k: v for k, v in g.items() if k != "model"} for g in good]), ensure_ascii=False, indent=1))
        total["kept"] += len(good)
        print(f"{tid}: {len(good)} atoms, {len(covered)}/{len(ls)} lines covered ({100 * len(covered) // max(1, len(ls))}%), "
              + str(dict(collections.Counter(g['model'].split('/')[0] for g in good))))
    print(dict(total))


def cmd_load(a):
    """Reviewer verdicts (build/bank/review/<topic>.json: {"<atom id>": "ok" | "<reason>"}) -> sqlite."""
    db = sqlite3.connect(BANK / "bank.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS atoms (id TEXT PRIMARY KEY, topic TEXT NOT NULL, level INTEGER, lines TEXT, model TEXT, json TEXT NOT NULL)")
    total = collections.Counter()
    for tid, text in fiches(a.only):
        todo, review = BANK / "todo" / f"{tid}.json", BANK / "review" / f"{tid}.json"
        if not (todo.exists() and review.exists()):
            continue
        verdicts, atoms = json.loads(review.read_text()), json.loads(todo.read_text())["atoms"]
        authors = json.loads((BANK / "todo" / f"{tid}.authors").read_text())
        db.execute("DELETE FROM atoms WHERE topic=?", (tid,))
        for x in atoms:
            x["model"] = authors[x["id"]]
            v = verdicts.get(x["id"])
            total["unreviewed" if v is None else "accepted" if v == "ok" else "rejected"] += 1
            total[f"{x['model'].split('/')[0]} {'ok' if v == 'ok' else 'no'}"] += 1
            if v == "ok":
                db.execute("INSERT OR REPLACE INTO atoms VALUES (?,?,?,?,?,?)",
                           (x["id"], tid, x["level"], json.dumps(x["lines"]), x["model"], json.dumps(x, ensure_ascii=False)))
    db.commit()
    print(dict(total))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["lines", "free", "test", "check", "load"])
    ap.add_argument("--only", default=""); ap.add_argument("--jobs", type=int, default=3); ap.add_argument("--chunks", type=int, default=2)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)
    if D.FAILS:
        sys.exit(f"{len(D.FAILS)} failure(s), see FAIL lines above")
