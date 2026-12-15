#!/usr/bin/env python3
"""Build driver: ENS PDFs -> topic files (<10k tokens each), free workers + Haiku supervision.

All state is files under BUILD (default ./build). Every step is idempotent: it skips work
whose output exists, so a crash or a rate-limit storm only costs a re-run.

  prune    delete everything derived from files that changed or vanished (needs corpus.json)
  see      free vision models (in pi) describe visual pages          build/<doc>/see/pNNN.md
  plan     free text model splits a document into topics             build/<doc>/plan.json
  draft    free text model writes each topic file                    build/topics/<id>/draft.md
  queue    writes review tasks for Haiku supervisors                 build/review/<id>.task.json
  apply    reads Haiku verdicts: accept -> topics/, revise -> redraft with feedback (max 2),
           then quarantine. Nothing is accepted without a verdict file.
  check    validates the final tree (size, links, provenance)

Workers never see each other and never grade themselves. Haiku (separate subagents, which
can read the page images) is the only gate between a draft and topics/.
"""
import argparse, json, re, shutil, subprocess, sys, threading, time, itertools
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VISION = ["nvidia/nemotron-3.5-super-vl:free", "meta/muse-ember-1.1:free",
          "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
          "google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"]
TEXT = ["nvidia/nemotron-3-ultra-550b-a55b:free", "meta/muse-ember-1.1:free",
        "nvidia/nemotron-3.5-lightning:free", "openrouter/free"]
MAX_TOKENS, TARGET_TOKENS = 10_000, 6_000
CHARS_PER_TOKEN = 3.2          # conservative for French; an estimate, `check` reports it as such
MAX_REVISIONS = 2
PROMPT_VERSION = "1"   # bump when TEMPLATE or the plan prompt changes: `prune` then regenerates every topic
_rr = itertools.count()
_lock = threading.Lock()


FAILS = []          # every FAIL is recorded here; main() exits non-zero if any


def fail(what, why):
    FAILS.append(what); print("FAIL", what, why, flush=True)


def write(path: Path, text: str):
    """Atomic: a crash leaves the old file or none, never a truncated one."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text); tmp.replace(path)


def first_json(out: str):
    """The first complete JSON object in a model answer (tolerates prose and stray braces)."""
    i = out.find("{")
    if i < 0:
        raise ValueError("no JSON object")
    return json.JSONDecoder().raw_decode(out[i:])[0]


def est_tokens(s: str) -> int:
    return int(len(s) / CHARS_PER_TOKEN)


class Limited(Exception): ...


def pi(model, prompt, files=(), cwd=".", timeout=240):
    cmd = ["pi", "--print", "--no-session", "--no-tools", "--model", f"openrouter/{model}", prompt,
           *[f"@{f}" for f in files]]
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Limited("timeout")
    out = (r.stdout or "").strip()
    if r.returncode != 0 or not out or re.match(r"^\d{3}: \{", out) or '"code":429' in out[:400]:
        raise Limited((out or r.stderr)[:160].replace("\n", " "))
    return out


def ladder(models, prompt, files=(), cwd=".", check=None, tries=2):
    """Rotate the starting model per call; on a limit or a failed check go to the next."""
    with _lock:
        start = next(_rr)
    errs = []
    for t in range(tries):
        for i in range(len(models)):
            m = models[(start + i) % len(models)]
            try:
                out = pi(m, prompt, files, cwd)
                if check:
                    bad = check(out)
                    if bad:
                        errs.append(f"{m}: {bad}"); continue
                return m, out
            except Limited as e:
                errs.append(f"{m}: {e}")
        if t + 1 < tries:
            time.sleep(20 * (t + 1))
    raise RuntimeError(" | ".join(errs[-4:]))


def excluded():
    """pipeline/exclude.txt: one regex per line (# comments). Administrative documents never become topics."""
    f = Path(__file__).with_name("exclude.txt")
    pats = [l.strip() for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")] if f.exists() else []
    return re.compile("|".join(f"(?:{p})" for p in pats)) if pats else None


def docs(build: Path, only=""):
    """Documents of the corpus, `only` being a regex on the path. Excluded ones are skipped."""
    ex, sel = excluded(), re.compile(only) if only else None
    for m in sorted(build.glob("*/meta.json")):
        meta = json.loads(m.read_text())
        if ex and ex.search(meta["rel"]):
            continue
        if sel and not sel.search(meta["rel"]):
            continue
        yield m.parent, meta


# ---------------- see ----------------
def cmd_see(a):
    build = Path(a.build)
    jobs = []
    for d, meta in docs(build, a.only):
        todo = [p for p in meta["visual"] if not (d / "see" / f"p{p:03d}.md").exists()]
        for i in range(0, len(todo), 3):
            jobs.append((d, todo[i:i + 3]))
    print(f"see: {len(jobs)} calls", flush=True)

    def run(job):
        d, pages = job
        names = [f"pages/p{p:03d}.jpg" for p in pages]
        order = ", ".join(f"image {i+1} = page {p}" for i, p in enumerate(pages))
        prompt = ("Ce sont des diapositives d'un cours universitaire (" + order + "). Pour CHAQUE image, "
                  "écris une section commençant exactement par '### p.<numéro>'. Dedans, en français : "
                  "1) le texte visible important, transcrit ; 2) ce que montrent les schémas, graphiques, "
                  "cartes ou photos (axes, unités, valeurs lues, relations, légendes) ; 3) la conclusion que "
                  "la figure sert à établir. Factuel, n'invente aucune valeur illisible : écris 'illisible'.")
        def check(out):
            miss = [p for p in pages if not re.search(rf"(?m)^### p\.{p}\s*$", out)]
            return f"missing {miss}" if miss else None
        try:
            m, out = ladder(VISION, prompt, names, cwd=d, check=check)
        except RuntimeError as e:
            fail(f"see {d.name} {pages}", e); return
        parts = re.split(r"(?m)^### p\.(\d+)\s*$", out)
        for k in range(1, len(parts), 2):
            p = int(parts[k])
            if p in pages:
                (d / "see").mkdir(exist_ok=True)
                write(d / "see" / f"p{p:03d}.md", parts[k + 1].strip() + f"\n\n<!-- {m} -->\n")
        print("see ok", d.name, pages, m, flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, jobs))


# ---------------- merged document text ----------------
def merged(d: Path, meta, lo=1, hi=None):
    hi = hi or meta["pages"]
    out = []
    for p in range(lo, hi + 1):
        t = (d / "text" / f"p{p:03d}.txt").read_text()
        s = d / "see" / f"p{p:03d}.md"
        blk = f"## p.{p}\n{t}\n"
        if s.exists():
            blk += f"[FIGURE p.{p}]\n{s.read_text().split('<!--')[0].strip()}\n"
        out.append(blk)
    return "\n".join(out)


# ---------------- plan ----------------
def cmd_plan(a):
    build = Path(a.build)
    for d, meta in docs(build, a.only):
        f = d / "plan.json"
        if f.exists():
            continue
        (d / "merged.md").write_text(merged(d, meta))
        n = meta["pages"]
        prompt = (f"Voici un document de cours de {n} pages (fichier joint, pages marquées '## p.N'). "
                  f"Découpe-le en sujets d'étude cohérents : chacun couvre un intervalle contigu de pages, "
                  f"environ 5 à 20 pages, un seul concept central, de sorte que sa version condensée tienne "
                  f"en {TARGET_TOKENS} tokens. Les titres et les concepts sont rédigés EN FRANÇAIS (jamais en anglais, "
                  f"même si le cours cite des termes anglais). Les intervalles couvrent TOUTES les pages 1..{n} sans trou ni "
                  f"recouvrement (pages administratives/titre incluses dans le sujet voisin). Réponds par "
                  f'UN SEUL JSON, sans texte autour : {{"topics":[{{"title":"...","first":1,"last":9,'
                  f'"concepts":["..."]}}]}}')
        def check(out):
            try:
                j = first_json(out)
                t = j["topics"]; pos = 1
                for x in t:
                    if not str(x.get("title", "")).strip(): return f"topic without title: {x}"
                    if english(x["title"]): return f"title not in French: {x['title']!r}"
                    if x["first"] != pos or x["last"] < x["first"]: return f"range break at {x}"
                    pos = x["last"] + 1
                return None if pos == n + 1 else f"covers to {pos-1}, doc has {n}"
            except Exception as e:
                return f"bad json: {e}"
        try:
            m, out = ladder(TEXT, prompt, ["merged.md"], cwd=d, check=check)
        except RuntimeError as e:
            fail(f"plan {meta['rel']}", e); continue
        plan = first_json(out)
        plan["model"] = m
        write(f, json.dumps(plan, ensure_ascii=False, indent=1))
        print("plan ok", meta["rel"], len(plan["topics"]), "topics", m, flush=True)


EN_WORDS = {"the", "and", "of", "with", "for", "to", "from", "between", "current", "course", "state", "overview",
            "introduction to", "foundations", "basics", "analysis", "model", "models"}


FR_WORDS = {"de", "du", "des", "la", "le", "les", "et", "en", "un", "une", "au", "aux", "sur", "par", "pour",
            "dans", "ou", "d", "l", "à", "entre", "avec", "sans", "vers"}


def english(title: str) -> bool:
    """True when a title is evidently English: English-only words and no French function word."""
    w = re.findall(r"[a-zà-ÿ]+", title.lower())
    en = sum(1 for x in w if x in EN_WORDS or x.endswith(("ity", "ing", "ics")))
    fr = sum(1 for x in w if x in FR_WORDS) + (1 if re.search(r"[éèêàâôùûçî]", title.lower()) else 0)
    return en >= 2 or (en >= 1 and fr == 0)


def topic_id(meta, i):
    return f"{meta['id']}-{i:02d}"


# ---------------- draft ----------------
TEMPLATE = """Rédige en français la fiche d'étude du sujet « {title} » à partir UNIQUEMENT du texte joint \
(pages {first}-{last} ; les blocs [FIGURE] décrivent les schémas). Format exact, markdown, rien avant ni après :

## À retenir
(6 à 12 puces : les idées que l'examen peut demander)
## Définitions
(chaque terme défini dans le cours : **terme** : définition fidèle)
## Faits, chiffres, dates, formules
(TOUS les nombres, dates, noms d'auteurs, formules du cours ; ne rien arrondir ni inventer)
## Schémas
(pour chaque figure utile : « p.N : ce qu'elle montre » — décris seulement ce qui est visible ou écrit sur la page, sans conclusion ni interprétation que le cours n'énonce pas)
## Pièges et controverses
(UNIQUEMENT ce que le cours lui-même signale comme piège, erreur fréquente ou débat, avec sa page ; \
si le cours n'en dit rien, OMETS entièrement cette section, titre compris)

Longueur visée : {target} tokens, maximum absolu {cap}. Chaque affirmation doit se trouver dans le texte joint ; \
cite la page entre parenthèses (p.N) en fin de puce. Si une valeur est illisible, écris « illisible » dans cette seule puce, ne devine pas, et ne remplis pas la fiche de remarques \
sur la lisibilité. Règles de rédaction : la fiche est lue par un étudiant ; n'y écris AUCUNE remarque sur ton travail ou sur \
le « texte joint », « le texte », « la transcription » ou les « blocs [FIGURE] » ; n'ajoute aucune conclusion, exemple ou \
mise en garde absents du cours ; recopie les formules exactement (en LaTeX entre $ ou $$) ; écris uniquement en français \
(pas d'autre langue, sauf les termes anglais que le cours emploie) ; relis chaque formule et chaque nombre avant de répondre."""


# working notes a model leaves in a fiche. "transcription" alone is NOT one: it is a biology word (gene expression) and used to
# delete every line that carried it; only the remarks about the attached text are matched.
NOTE_RE = re.compile(r"illisible|texte joint|le texte fourni|transcription (?:du texte|fournie|de l'image|automatique)|"
                     r"(?:la|cette|selon la|d'après la) transcription (?:est|semble|indique|ne)|\bOCR\b|lecture incertaine|filigrane|watermark", re.I)


def scrub(md: str) -> str:
    """Drop working notes the model leaves in a fiche (unreadable-value remarks, mentions of the attached text) and
    a Pièges section that has no real content. Headings are never removed except an empty Pièges section."""
    lines = [l for l in md.split("\n") if l.startswith("#") or not NOTE_RE.search(l)]
    out = "\n".join(lines)
    head, sep, tail = out.partition("## Pièges et controverses")
    if sep:
        body = [l for l in tail.split("\n") if l.strip() and not re.search(r"ne signale pas de piège|aucun piège", l, re.I)]
        if not any(l.strip().startswith(("-", "*")) or len(l.strip()) > 40 for l in body):
            return head.rstrip() + "\n"
        out = head + sep + "\n" + "\n".join(l for l in tail.split("\n") if not re.search(r"ne signale pas de piège", l, re.I))
    return out


def draft_one(d, meta, i, t, feedback=None, revisions=0):
    tid = topic_id(meta, i)
    td = d.parent / "topics" / tid
    td.mkdir(parents=True, exist_ok=True)
    src = td / "source.md"
    src.write_text(merged(d, meta, t["first"], t["last"]))
    prompt = TEMPLATE.format(title=t["title"], first=t["first"], last=t["last"],
                             target=TARGET_TOKENS, cap=MAX_TOKENS)
    if feedback:
        prompt += "\n\nUne première version a été rejetée par le relecteur. Corrige exactement ces points :\n" + feedback
    def check(out):
        if not out.lstrip().startswith("## À retenir"): return "format: must start with '## À retenir'"
        if est_tokens(out) > MAX_TOKENS: return f"too long: ~{est_tokens(out)} tokens"
        for h in ("## Définitions", "## Faits, chiffres, dates, formules", "## Schémas"):
            if h not in out: return f"truncated or malformed: missing '{h}'"
        last = out.strip().split("\n")[-1]
        if last.startswith("#"): return "truncated: ends on a heading"
        return None
    m, out = ladder(TEXT, prompt, ["source.md"], cwd=td, check=check)
    out = scrub(out)
    write(td / "draft.md", out.strip() + "\n")
    st = {"id": tid, "doc": meta["id"], "rel": meta["rel"], "title": t["title"],
          "first": t["first"], "last": t["last"], "concepts": t.get("concepts", []),
          "model": m, "tokens_est": est_tokens(out), "status": "drafted", "revisions": revisions,
          "prompt_version": PROMPT_VERSION}
    write(td / "state.json", json.dumps(st, ensure_ascii=False, indent=1))
    return st


def cmd_draft(a):
    build = Path(a.build)
    jobs = []
    for d, meta in docs(build, a.only):
        pf = d / "plan.json"
        if not pf.exists():
            continue
        for i, t in enumerate(json.loads(pf.read_text())["topics"], 1):
            if not (build / "topics" / topic_id(meta, i) / "state.json").exists():
                jobs.append((d, meta, i, t))
    print(f"draft: {len(jobs)} topics", flush=True)
    def run(j):
        try:
            st = draft_one(*j); print("draft ok", st["id"], st["tokens_est"], "tok", st["model"], flush=True)
        except RuntimeError as e:
            fail(f"draft {topic_id(j[1], j[2])}", e)
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, jobs))


# ---------------- review protocol ----------------
def cmd_queue(a):
    build = Path(a.build); (build / "review").mkdir(exist_ok=True)
    n = 0
    for sf in sorted((build / "topics").glob("*/state.json")):
        st = json.loads(sf.read_text())
        rv = build / "review" / f"{st['id']}.verdict.json"
        if st["status"] != "drafted" or rv.exists():
            continue
        d = build / st["doc"]; td = sf.parent
        imgs = [str(d / "pages" / f"p{p:03d}.jpg") for p in range(st["first"], st["last"] + 1)
                if (d / "pages" / f"p{p:03d}.jpg").exists()][:6]
        task = {"id": st["id"], "title": st["title"], "draft": str(td / "draft.md"),
                "source": str(td / "source.md"), "images": imgs,
                "verdict_file": str(rv), "pages": [st["first"], st["last"]]}
        (build / "review" / f"{st['id']}.task.json").write_text(json.dumps(task, ensure_ascii=False, indent=1))
        n += 1
    print(f"queue: {n} tasks in {build/'review'}")


def load_verdict(vf: Path):
    v = json.loads(vf.read_text())
    if v.get("verdict") not in ("accept", "revise"):
        raise ValueError(f"verdict must be 'accept' or 'revise', got {v.get('verdict')!r}")
    if v["verdict"] == "revise" and not (v.get("issues") or str(v.get("reason", "")).strip()):
        raise ValueError("a 'revise' verdict must carry issues or a reason")
    return v


def cmd_apply(a):
    build = Path(a.build); out = Path(a.out); out.mkdir(exist_ok=True)
    c = {"accepted": 0, "redrafted": 0, "quarantined": 0, "waiting": 0, "invalid": 0}
    redo = []
    for sf in sorted((build / "topics").glob("*/state.json")):
        st = json.loads(sf.read_text()); td = sf.parent
        if a.only and not re.search(a.only, st["rel"]):
            continue
        vf = build / "review" / f"{st['id']}.verdict.json"
        if st["status"] != "drafted":
            continue
        if not vf.exists():
            c["waiting"] += 1; continue
        try:
            v = load_verdict(vf)
        except (ValueError, json.JSONDecodeError) as e:
            c["invalid"] += 1; fail(f"verdict {st['id']}", e); continue
        if v["verdict"] == "accept":
            course = re.sub(r"[^a-z0-9]+", "-", st["rel"].split("/")[0].lower()).strip("-")
            body = (td / "draft.md").read_text()
            title = st["title"].replace('"', "'")
            fm = ["---", f"id: {st['id']}", f'title: "{title}"', f"course: {course}",
                  f'source: "{st["rel"].replace(chr(34), chr(39))}"', f"pages: [{st['first']}, {st['last']}]",
                  f"tokens_est: {st['tokens_est']}", f"concepts: {json.dumps(st['concepts'], ensure_ascii=False)}",
                  f"worker: {st['model']}", f"reviewed_by: {st.get('reviewer', 'haiku-5.5')}",
                  *([f"origin: {st['origin']}"] if st.get("origin") else []), "---", "", f"# {title}", ""]
            (out / course).mkdir(exist_ok=True)
            write(out / course / f"{st['id']}.md", "\n".join(fm) + body)
            st["status"] = "accepted"; c["accepted"] += 1
        elif st["revisions"] >= MAX_REVISIONS:
            st["status"] = "quarantined"; c["quarantined"] += 1
            fail(f"quarantined {st['id']}", f"{st['title']}: rejected {st['revisions']+1} times")
        elif st["model"] == "haiku":          # written by a subagent: fixed by one too (agent.py fix), not by a free model
            c["to_fix"] = c.get("to_fix", 0) + 1; continue
        else:
            redo.append((st, td, vf, v))
            continue
        write(sf, json.dumps(st, ensure_ascii=False, indent=1))

    def redraft(job):
        st, td, vf, v = job
        d = build / st["doc"]
        plan = json.loads((d / "plan.json").read_text())["topics"]
        i = int(st["id"].rsplit("-", 1)[1])
        fb = "\n".join(f"- {x}" for x in v.get("issues", [])) or str(v["reason"])
        meta = json.loads((d / "meta.json").read_text())
        n = st["revisions"] + 1
        try:
            draft_one(d, meta, i, plan[i - 1], feedback=fb, revisions=n)
        except RuntimeError as e:
            fail(f"redraft {st['id']}", e); return 0
        # only now is the verdict consumed; the old draft is kept next to it
        vf.rename(td / f"verdict.rev{n-1}.json")
        return 1

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max(1, a.jobs)) as ex:
        c["redrafted"] = sum(ex.map(redraft, redo))
    print(json.dumps(c))


def cmd_prune(a):
    """Make build/ and topics/ describe the corpus as it is now, and nothing else.
    Removes completely: derived data of vanished/changed files, topics made by an older prompt."""
    build, out = Path(a.build), Path(a.out)
    cf = build / "corpus.json"
    if not cf.exists():
        sys.exit(f"{cf} missing: run render (sync.sh) first, refusing to guess what is stale")
    corpus = json.loads(cf.read_text())
    gone = {"docs": 0, "topics": 0, "published": 0}
    for dd in [p for p in build.iterdir() if p.is_dir() and re.fullmatch(r"[0-9a-f]{12}", p.name)]:
        if dd.name not in corpus:
            shutil.rmtree(dd); gone["docs"] += 1
        else:
            m = json.loads((dd / "meta.json").read_text())
            if m["rel"] != corpus[dd.name][0]:       # file renamed or moved, same bytes
                m["rel"] = corpus[dd.name][0]; write(dd / "meta.json", json.dumps(m, ensure_ascii=False, indent=1))
    drop = set()
    for sf in (build / "topics").glob("*/state.json"):
        st = json.loads(sf.read_text())
        if st["doc"] not in corpus or st.get("prompt_version") != PROMPT_VERSION:
            drop.add(st["id"]); shutil.rmtree(sf.parent); gone["topics"] += 1
        elif st["rel"] != corpus[st["doc"]][0]:
            st["rel"] = corpus[st["doc"]][0]; write(sf, json.dumps(st, ensure_ascii=False, indent=1))
    for f in out.rglob("*.md"):
        tid = re.search(r"(?m)^id: (\S+)", f.read_text())
        if tid and (tid.group(1) in drop or tid.group(1).split("-")[0] not in corpus):
            f.unlink(); gone["published"] += 1
    for f in (build / "review").glob("*.json") if (build / "review").exists() else []:
        if f.name.split(".")[0] in drop or f.name.split("-")[0] not in corpus:
            f.unlink()
    for dd in out.glob("*/"):
        if dd.is_dir() and not any(dd.iterdir()):
            dd.rmdir()
    print(json.dumps(gone))


def cmd_check(a):
    out = Path(a.out); bad = 0; tot = 0; mx = 0
    for f in sorted(out.rglob("*.md")):
        t = f.read_text(); tot += 1
        n = est_tokens(t); mx = max(mx, n)
        if n > MAX_TOKENS:
            print("TOO LONG", f, n); bad += 1
        if not re.search(r"(?m)^reviewed_by: ", t):
            print("NO REVIEWER", f); bad += 1
        if "## À retenir" not in t:
            print("BAD FORMAT", f); bad += 1
    print(json.dumps({"topics": tot, "max_tokens_est": mx, "problems": bad}))
    sys.exit(1 if bad else 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prune", "see", "plan", "draft", "queue", "apply", "check"])
    ap.add_argument("--build", default="build"); ap.add_argument("--out", default="topics")
    ap.add_argument("--only", default=""); ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)
    if FAILS:
        sys.exit(f"{len(FAILS)} failure(s), see FAIL lines above")

if __name__ == "__main__":
    main()
