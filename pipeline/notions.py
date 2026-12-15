#!/usr/bin/env python3
"""Notion coverage: which notions of a course are asked about, and under which angles.

  snapshot   copy the served question cache (read-only copy made by hand)      build/notions/live.sqlite
  notions    a free model names the notions of each fiche (course notions, not isolated facts)   build/notions/n/<topic>.json
  tag        two free models, independently, give each served question (notion, angle)           build/notions/t/<topic>.<A|B>.json
  matrix     notions x angles per course, plus how often the two taggers agree

An angle is the way a notion is questioned (ANGLES). A notion is "solid" when >= 3 distinct angles are asked about it.
--only is a regex on "<course>/<topic id>"; the default scope is the three priority courses.
"""
import argparse, collections, json, re, sqlite3, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import driver as D

OUT = Path("build/notions")
SCOPE = "s5-bio-sant-commune-1|math-matiques-tronc-commun|s5-maths-biostatistiques"
ANGLES = {
    "def": "reconnaître / définir : l'énoncé, la formule, le nom, ce que c'est",
    "why": "mécanisme / raison : pourquoi c'est vrai, à quoi ça sert, comment ça marche",
    "app": "appliquer : un cas neuf, un calcul, une situation concrète à traiter",
    "dis": "distinguer : ce qui sépare la notion d'une notion voisine ou d'une confusion classique",
    "lim": "conditions / limites : hypothèses, quand ça ne marche plus, contre-exemple",
    "int": "interpréter / conséquence : ce que le résultat signifie, ce qu'il implique",
}
TAGGERS = {"A": "meta/muse-ember-1.1:free", "B": "nvidia/nemotron-3.5-lightning:free"}
WRITERS = ["meta/muse-ember-1.1:free", "nvidia/nemotron-3.5-lightning:free"]


def safe(chk, s):
    try:
        return chk(jp(s))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return f"unreadable: {e}"[:100]


def jp(out):
    """First JSON object of a model answer. Models write LaTeX in JSON strings: a backslash that is not a JSON escape of
    \\ \" or / is taken as a literal backslash (so \\theta, \\nu, \\frac survive instead of becoming a tab or a newline)."""
    if True:        # always: \\theta is a valid JSON escape (tab) that would silently corrupt the maths
        return D.first_json(re.sub(r'\\(\\|"|/)|\\', lambda m: m[0] if m[1] else "\\\\", out))


def fiches(only):
    for f in sorted(Path("topics").glob("*/*.md")):
        key = f"{f.parent.name}/{f.stem}"
        if re.search(only or SCOPE, key):
            t = f.read_text()
            yield f.stem, f.parent.name, t


def meta(text, k):
    m = re.search(rf'(?m)^{k}: (.*)$', text)
    return m[1].strip('"') if m else ""


def body(text):
    return text.split("---", 2)[-1].strip()


def ask(model, prompt, check):
    """One model, no fallback (the point of two taggers is that they differ); one retry."""
    err = None
    for _ in range(2):
        try:
            o = jp(D.pi(model, prompt, timeout=300))
            err = check(o)
            if not err:
                return o
        except (D.Limited, ValueError) as e:
            err = str(e)[:150]
    raise RuntimeError(err)


NOTION_PROMPT = """Fiche de cours (ENS, CPES), titre : {title}. Notions annotées automatiquement (bruitées) : {concepts}

{body}

Établis la liste des NOTIONS de cette fiche : 2 à 8 idées que l'étudiant doit comprendre, chacune nommée par un groupe \
nominal court (« estimateur du maximum de vraisemblance », « présentation de l'antigène »), pas un fait isolé, pas un \
exemple, pas une référence bibliographique. Regroupe les faits qui illustrent une même idée. Pour chacune, une phrase \
« gloss » qui dit ce qu'il faut en comprendre, d'après la fiche.
Réponds par UN SEUL JSON : {{"notions":[{{"name":"...","gloss":"..."}}]}}"""


def cmd_notions(a):
    (OUT / "n").mkdir(parents=True, exist_ok=True)
    jobs = [(tid, course, t) for tid, course, t in fiches(a.only) if not (OUT / "n" / f"{tid}.json").exists()]

    def one(job):
        tid, course, t = job
        p = NOTION_PROMPT.format(title=meta(t, "title"), concepts=meta(t, "concepts"), body=body(t))
        chk = lambda o: None if isinstance(o.get("notions"), list) and 1 <= len(o["notions"]) <= 12 and all(
            isinstance(x, dict) and x.get("name") and x.get("gloss") for x in o["notions"]) else "bad notions"
        try:
            m, raw = D.ladder(WRITERS, p, check=lambda s: safe(chk, s))
        except RuntimeError as e:
            D.fail(f"notions {tid}", e); return
        ns = jp(raw)["notions"]
        D.write(OUT / "n" / f"{tid}.json", json.dumps(dict(topic=tid, course=course, model=m, notions=ns), ensure_ascii=False, indent=1))
        print(tid, len(ns), m.split("/")[-1], flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(one, jobs))


def served(tid):
    db = sqlite3.connect(OUT / "live.sqlite")
    return [json.loads(j) for (j,) in db.execute("SELECT json FROM q WHERE topic=? ORDER BY ts", (tid,))]


def show(q):
    if q["type"] == "input":
        return f"{q['prompt']}  → {q['accept'][0]}"
    good = " ; ".join(q["options"][i] for i in q["correct"])
    return f"{q['prompt']}  → {good}"


TAG_PROMPT = """Notions d'une fiche de cours ({title}) :
{notions}

Angles possibles :
{angles}

Questions déjà posées aux étudiants (avec la bonne réponse) :
{qs}

Pour CHAQUE question, donne la notion qu'elle teste (le numéro, 0 si aucune) et l'angle sous lequel elle la teste. \
Juge ce que la question demande vraiment à l'étudiant, pas son habillage : une question qui demande seulement de \
retrouver un nom, un nombre ou une formule est « def » même si elle parle d'une différence.
Réponds par UN SEUL JSON : {{"tags":[{{"q":1,"notion":2,"angle":"def"}}]}}, une entrée par question."""


def cmd_tag(a):
    (OUT / "t").mkdir(parents=True, exist_ok=True)
    jobs = []
    for f in sorted((OUT / "n").glob("*.json")):
        n = json.loads(f.read_text())
        if re.search(a.only or SCOPE, f"{n['course']}/{n['topic']}"):
            for who in a.taggers:
                if not (OUT / "t" / f"{n['topic']}.{who}.json").exists():
                    jobs.append((n, who))

    def one(job):
        n, who = job
        qs = served(n["topic"])
        if not qs:
            return
        p = TAG_PROMPT.format(title=n["topic"], notions="\n".join(f"{i}. {x['name']} : {x['gloss']}" for i, x in enumerate(n["notions"], 1)),
                              angles="\n".join(f"- {k} : {v}" for k, v in ANGLES.items()),
                              qs="\n".join(f"{i}. {show(q)}" for i, q in enumerate(qs, 1)))
        chk = lambda o: None if isinstance(o.get("tags"), list) and all(
            isinstance(t, dict) and t.get("angle") in ANGLES and isinstance(t.get("notion"), int) and isinstance(t.get("q"), int)
            for t in o["tags"]) else "bad tags"
        try:
            o = ask(TAGGERS[who], p, chk)
        except RuntimeError as e:
            D.fail(f"tag {n['topic']}.{who}", e); return
        tags = {t["q"]: (t["notion"], t["angle"]) for t in o["tags"] if 1 <= t["q"] <= len(qs) and 0 <= t["notion"] <= len(n["notions"])}
        D.write(OUT / "t" / f"{n['topic']}.{who}.json", json.dumps(dict(topic=n["topic"], model=TAGGERS[who],
                ids=[q["id"] for q in qs], tags={str(k): v for k, v in tags.items()}), ensure_ascii=False))
        print(n["topic"], who, f"{len(tags)}/{len(qs)}", flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(one, jobs))


def load_tags(tid, who):
    f = OUT / "t" / f"{tid}.{who}.json"
    if not f.exists():
        return {}
    j = json.loads(f.read_text())
    return {j["ids"][int(k) - 1]: tuple(v) for k, v in j["tags"].items()}


def cmd_matrix(a):
    per_course = collections.defaultdict(lambda: dict(notions=0, solid=0, cells=collections.Counter(), qs=0, tagged=0, agree_n=0, agree_a=0, both=0))
    worst = []
    for f in sorted((OUT / "n").glob("*.json")):
        n = json.loads(f.read_text())
        c = per_course[n["course"]]
        A, B = load_tags(n["topic"], "A"), load_tags(n["topic"], "B")
        ids = set(A) | set(B)
        c["qs"] += len(served(n["topic"]))
        have = collections.defaultdict(set)          # notion index -> angles, only where the two taggers agree on the angle
        for i in ids:
            if i in A and i in B:
                c["both"] += 1
                c["agree_n"] += A[i][0] == B[i][0]
                c["agree_a"] += A[i][1] == B[i][1]
                if A[i][0] == B[i][0] and A[i][0] > 0 and A[i][1] == B[i][1]:
                    have[A[i][0]].add(A[i][1]); c["cells"][A[i][1]] += 1
        for k, x in enumerate(n["notions"], 1):
            c["notions"] += 1
            c["solid"] += len(have[k]) >= 3
            worst.append((len(have[k]), n["course"], n["topic"], x["name"]))
    print("angle counted only when both taggers agree on notion and angle\n")
    for course, c in per_course.items():
        print(f"{course}: {c['notions']} notions, solid (>=3 angles) {c['solid']} = {100 * c['solid'] // max(1, c['notions'])}%")
        print("   questions", c["qs"], "| angle cells", dict(c["cells"]))
        if c["both"]:
            print(f"   tagger agreement on {c['both']} questions: notion {100 * c['agree_n'] // c['both']}%, angle {100 * c['agree_a'] // c['both']}%")
    zero = sum(1 for w in worst if w[0] == 0)
    print(f"\nnotions with no agreed question: {zero}/{len(worst)}")


# ------------------------------------------------------------------ writing the missing angles

WANT = 4            # distinct angles a notion should have; 'def' first, then the ones the taggers did not find


def server():
    """server/app.py (needs Python >= 3.10): its validate() is the only judge of a question's form."""
    sys.path.insert(0, "server")
    import app
    return app


def agreed():
    """topic -> notion index -> set of angles on which both taggers agree, from the served questions."""
    out = {}
    for f in sorted((OUT / "n").glob("*.json")):
        n = json.loads(f.read_text())
        A, B = load_tags(n["topic"], "A"), load_tags(n["topic"], "B")
        have = collections.defaultdict(set)
        for i in set(A) & set(B):
            if A[i] == B[i] and A[i][0] > 0:
                have[A[i][0]].add(A[i][1])
        out[n["topic"]] = (n, have)
    return out


ANGLE_HOW = {
    "def": "demande de reconnaître ou d'énoncer la définition, la formule, le nom exact de la notion",
    "why": "demande POURQUOI c'est vrai ou COMMENT cela fonctionne : la raison, le mécanisme, le rôle ; pas un nom à retrouver",
    "app": "pose un cas neuf (chiffres, situation, schéma décrit en mots) où il faut appliquer la notion pour conclure ou calculer",
    "dis": "oppose la notion à une notion voisine ou à une confusion classique : l'étudiant doit dire ce qui les sépare ou laquelle s'applique",
    "lim": "porte sur les hypothèses, les conditions de validité, ou un cas où la notion ne s'applique plus ou échoue",
    "int": "demande ce que le résultat signifie, ce qu'il implique, ou ce qu'une mauvaise lecture lui ferait dire",
}

WRITE_PROMPT = """Tu écris des questions de quiz pour des étudiants (CPES, ENS), en français, sur la fiche de cours ci-dessous ({title}). Chaque question porte sur UNE notion de la fiche et la teste sous UN angle imposé. Ce qu'on teste, c'est la \
compréhension de la notion : un étudiant qui a bien appris le cours, même dans d'autres notes, y répond sans le document.

Fiche :
{body}

Questions à écrire (notion, angle) :
{todo}

Angles :
{angles}

Pour chaque question :
- "type" : "single" (une seule bonne option), "multiple" (2 bonnes options ou plus) ou "input" (réponse courte) ;
- "prompt" : se comprend seule ; elle nomme la notion, l'objet ou le cas. Jamais « la fiche », « le cours », « la page », \
« le schéma ». Pas de question sur une source, un auteur, une date de publication ou l'organisation du cours ;
- "options" (3 à 5 pour single et multiple) et "correct" (indices à partir de 0) ; les mauvaises options sont de vraies \
erreurs d'étudiant, de même forme que la bonne ; pour "input" : "accept" = liste de 1 à 3 réponses courtes admises ;
- "explanation" : une ou deux phrases ;
- "evidence" : {{"quote": "<une ligne de la fiche copiée MOT POUR MOT, 300 caractères au plus, qui établit la réponse ou la règle appliquée>", "page": <entier ou null>}} ;
- "notion" : le numéro de la notion, "angle" : le code de l'angle demandé.
Si un angle n'a aucun sens pour une notion (rien à opposer, aucune limite dans la fiche), saute-le : n'invente rien \
qui ne soit pas établi par la fiche. Une réponse doit être indiscutable d'après la fiche.
Réponds par UN SEUL JSON : {{"questions":[...]}}"""


def cmd_gaps(a):
    """What is missing, per notion, as the writers will see it."""
    tot, notions = collections.Counter(), 0
    for tid, (n, have) in agreed().items():
        if not re.search(a.only or SCOPE, f"{n['course']}/{tid}"):
            continue
        for k, x in enumerate(n["notions"], 1):
            notions += 1
            tot[len(have[k])] += 1
    print(f"{notions} notions; by number of agreed angles: {dict(sorted(tot.items()))}")
    print("questions to write for", WANT, "angles each:", sum(max(0, WANT - c) * v for c, v in tot.items()))


def requests_for(n, have):
    """[(notion index, angle)]: def first if missing, then the missing angles in the order of ANGLES, up to WANT in all."""
    out = []
    for k, _ in enumerate(n["notions"], 1):
        miss = [g for g in ANGLES if g not in have[k]]
        out += [(k, g) for g in miss[:max(0, WANT - len(have[k]))]]
    return out


def cmd_write(a):
    S = server()
    (OUT / "w").mkdir(parents=True, exist_ok=True)
    jobs = []
    for tid, (n, have) in agreed().items():
        if re.search(a.only or SCOPE, f"{n['course']}/{tid}"):
            for i, c in enumerate(range(0, len(reqs := requests_for(n, have)), 8)):
                if not (OUT / "w" / f"{tid}.{i:02d}.json").exists():
                    jobs.append((tid, i, reqs[c:c + 8], n))
    if a.limit:
        jobs = jobs[:a.limit]
    topics = {t["id"]: t for t in S.Topics(Path("topics")).all().values()}

    def one(job):
        tid, i, reqs, n = job
        t = topics[tid]
        p = WRITE_PROMPT.format(title=t["title"], body=t["body"],
                                todo="\n".join(f"- notion {k} « {n['notions'][k - 1]['name']} » ({n['notions'][k - 1]['gloss'][:160]}) : angle {g}" for k, g in reqs),
                                angles="\n".join(f"- {g} : {ANGLE_HOW[g]}" for g in ANGLES))
        chk = lambda o: None if isinstance(o.get("questions"), list) else "no questions"
        try:
            m, raw = D.ladder(WRITERS, p, check=lambda s: safe(chk, s))
        except RuntimeError as e:
            D.fail(f"write {tid}.{i}", e); return
        kept, why = [], collections.Counter()
        for q in jp(raw)["questions"]:
            try:
                k, g = int(q.pop("notion")), q.pop("angle")
                if g not in ANGLES or not 1 <= k <= len(n["notions"]):
                    raise ValueError("notion or angle")
                S.snap_quote(q, t["body"])
                out = S.validate(q, t)
                if bad_q := quality_problem(out):
                    raise ValueError(bad_q)
                out["id"] = __import__("hashlib").sha256((t["sha"] + S.norm(out["prompt"])).encode()).hexdigest()[:12]
                kept.append(dict(q=out, notion=k, angle=g, asked=(k, g) in reqs, writer=m))
            except (ValueError, TypeError, KeyError, AttributeError) as e:
                why[str(e)[:60]] += 1
        D.write(OUT / "w" / f"{tid}.{i:02d}.json", json.dumps(dict(topic=tid, requests=reqs, kept=kept, rejected=dict(why)), ensure_ascii=False, indent=1))
        print(tid, i, f"{len(kept)} valid / {len(reqs)} asked", dict(why), m.split("/")[-1], flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(one, jobs))


REVIEW_PROMPT = """Tu es un étudiant très fort de CPES, puis un relecteur. Voici la fiche de cours ({title}), puis des questions SANS \
leur corrigé.

Fiche :
{body}

Notions : 
{notions}

Questions :
{qs}

Pour chaque question : 1) réponds-y toi-même, d'après la fiche ("answer" : indices d'options à partir de 0, ou le texte court pour \
une réponse libre) ; 2) "angle" : l'angle sous lequel elle teste réellement la notion parmi
{angles}
3) "kind" : "notion" si la réponse relève d'une notion ou d'un raisonnement du cours, "data" si elle exige un chiffre, un \
nom propre ou une référence qui ne s'apprend pas comme une idée ; 4) "clear" : false si la question est ambiguë, mal formulée, \
ou a deux options défendables. Sois sévère.
Réponds par UN SEUL JSON : {{"reviews":[{{"q":1,"answer":[0],"angle":"why","kind":"notion","clear":true}}]}}"""


def cmd_review(a):
    S = server()
    (OUT / "r").mkdir(parents=True, exist_ok=True)
    topics = {t["id"]: t for t in S.Topics(Path("topics")).all().values()}
    jobs = [f for f in sorted((OUT / "w").glob("*.json")) if not (OUT / "r" / f.name).exists()]
    if a.limit:
        jobs = jobs[:a.limit]
    reviewers = ["nvidia/nemotron-3.5-lightning:free", "meta/muse-ember-1.1:free"]

    def one(f):
        w = json.loads(f.read_text())
        if not w["kept"]:
            D.write(OUT / "r" / f.name, json.dumps(dict(topic=w["topic"], verdicts=[]))); return
        t = topics[w["topic"]]
        n = json.loads((OUT / "n" / f"{w['topic']}.json").read_text())
        # a reviewer that did not write the questions
        pick = [m for m in reviewers if m not in {x["writer"] for x in w["kept"]}] or reviewers
        qs = "\n".join(f"{i}. [{x['q']['type']}] {x['q']['prompt']}" + ("".join(f"\n   {j}) {o}" for j, o in enumerate(x["q"].get("options", []))))
                       for i, x in enumerate(w["kept"], 1))
        p = REVIEW_PROMPT.format(title=t["title"], body=t["body"], qs=qs, angles="\n".join(f"- {g} : {v}" for g, v in ANGLES.items()),
                                 notions="\n".join(f"{i}. {x['name']}" for i, x in enumerate(n["notions"], 1)))
        chk = lambda o: None if isinstance(o.get("reviews"), list) else "no reviews"
        try:
            m, raw = D.ladder(pick, p, check=lambda s: safe(chk, s))
        except RuntimeError as e:
            D.fail(f"review {f.name}", e); return
        rv = {r["q"]: r for r in jp(raw)["reviews"] if isinstance(r, dict) and isinstance(r.get("q"), int)}
        verdicts = []
        for i, x in enumerate(w["kept"], 1):
            r, q = rv.get(i), x["q"]
            if not r:
                verdicts.append(dict(id=q["id"], ok=False, why="not reviewed")); continue
            if q["type"] == "input":
                solved = True            # free text: the answer is not checked blind; the grader handles it at serving time
            else:
                solved = isinstance(r.get("answer"), list) and sorted(r["answer"]) == sorted(q["correct"])
            why = ("blind answer differs" if not solved else "angle differs" if r.get("angle") != x["angle"] else
                   "specific data" if r.get("kind") != "notion" else "unclear" if r.get("clear") is not True else "")
            verdicts.append(dict(id=q["id"], ok=not why, why=why, reviewer=m))
        D.write(OUT / "r" / f.name, json.dumps(dict(topic=w["topic"], verdicts=verdicts), ensure_ascii=False, indent=1))
        print(f.name, f"{sum(v['ok'] for v in verdicts)}/{len(verdicts)} accepted", m.split("/")[-1], flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(one, jobs))


FRAMES = [r"dans cette situation biologique", r"^Pour distinguer «", r"^Dans la notion «", r"quelle proposition en donne le sens",
          r"^Quel mécanisme explique le rôle de «", r"quelle propriété faut-il retenir", r"^Quel rôle joue « ?[^»]+ ?» ?\?$"]
OPEN = re.compile(r"\b(Décrivez|Expliquez|Classez|Justifiez|Définissez|Reliez|Comparez|Commentez|Discutez|Analysez|Détaillez|Résumez)\b")


def quality_problem(q):
    """What validate() cannot see: a question that is a frame with the notion's name pasted in, an essay question in a closed
    format, a free-text answer nobody could type, or options cut out of a sentence. Returns the reason, or None."""
    prompt = q["prompt"]
    if any(re.search(f, prompt) for f in FRAMES):
        return "templated prompt: write the question about the case or the mechanism itself, not a frame around the notion's name"
    if OPEN.search(prompt):
        return "asks to describe/explain/classify: a closed question must have one short answer"
    if q["type"] == "input":
        for a in q["accept"]:
            if len(a) > 50 or len(a.split()) > 6:
                return f"free-text answer too long to be typed and matched ({a[:40]!r}...): ask for a term, a name, a number or a short phrase"
    else:
        for o in q["options"]:
            if len(o) > 220:
                return "an option is longer than 220 characters: keep options short"
            if len(o.split()) > 5 and o[:1].islower():
                return f"option cut out of a sentence ({o[:40]!r}...): each option is a full short proposition"
    if len(re.findall(r"«", prompt)) >= 2 and q["type"] != "multiple" and re.search(r"distinguer|différence", prompt) and len(prompt) < 120:
        return "templated 'distinguish A from B' frame: describe a concrete situation or a real confusion"
    return None


def cmd_requests(a):
    """One request file per fiche for the writers: what to write (notion, angle), the notions with their gloss, where the fiche is."""
    (OUT / "req").mkdir(parents=True, exist_ok=True)
    per = collections.Counter()
    for tid, (n, have) in agreed().items():
        if not re.search(a.only or SCOPE, f"{n['course']}/{tid}"):
            continue
        reqs = requests_for(n, have)
        if not reqs:
            continue
        fiche = next(Path("topics").glob(f"*/{tid}.md"))
        D.write(OUT / "req" / f"{tid}.json", json.dumps(dict(
            topic=tid, course=n["course"], title=meta(fiche.read_text(), "title"), fiche=str(fiche),
            notions=[dict(n=i, name=x["name"], gloss=x["gloss"], has=sorted(have[i])) for i, x in enumerate(n["notions"], 1)],
            angles={g: ANGLE_HOW[g] for g in ANGLES}, requests=[dict(notion=k, angle=g) for k, g in reqs],
            out=str(OUT / "w" / f"{tid}.luna.json")), ensure_ascii=False, indent=1))
        per[n["course"]] += len(reqs)
    print(dict(per), sum(per.values()), "questions requested")


def cmd_check(a):
    """Validate the questions a writer produced for one fiche with the server's own validate(): the file is
    {"topic": id, "questions": [{... server question format ..., "notion": n, "angle": "why"}]}. Valid ones are kept in
    build/notions/w/<topic>.luna.json (what `review` reads); every refusal is printed with its reason, so the writer can fix it."""
    S = server()
    topics = {t["id"]: t for t in S.Topics(Path("topics")).all().values()}
    src = json.loads(Path(a.only).read_text())
    t = topics[src["topic"]]
    req = json.loads((OUT / "req" / f"{src['topic']}.json").read_text())
    asked = {(r["notion"], r["angle"]) for r in req["requests"]}
    kept, bad = [], 0
    for i, q in enumerate(src["questions"], 1):
        try:
            k, g = int(q.pop("notion")), q.pop("angle")
            if g not in ANGLES or not 1 <= k <= len(req["notions"]):
                raise ValueError("notion or angle")
            S.snap_quote(q, t["body"])
            out = S.validate(q, t)
            if bad_q := quality_problem(out):
                raise ValueError(bad_q)
            out["id"] = __import__("hashlib").sha256((t["sha"] + S.norm(out["prompt"])).encode()).hexdigest()[:12]
            kept.append(dict(q=out, notion=k, angle=g, asked=(k, g) in asked, writer="luna"))
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            bad += 1; print(f"question {i}: REFUSED: {e}")
    (OUT / "w").mkdir(parents=True, exist_ok=True)
    wf = OUT / "w" / f"{src['topic']}.luna.json"
    if wf.exists():      # several files may feed one fiche (a first pass, then a rewrite of the refused pairs): merge, re-gated
        old = [x for x in json.loads(wf.read_text())["kept"] if not quality_problem(x["q"])]
        have = {x["q"]["id"] for x in kept}
        kept += [x for x in old if x["q"]["id"] not in have]
    D.write(wf, json.dumps(dict(topic=src["topic"], requests=[[r["notion"], r["angle"]] for r in req["requests"]],
            kept=kept, rejected={}), ensure_ascii=False, indent=1))
    print(f"{len(kept)} valid, {bad} refused, of {len(src['questions'])}; asked (notion, angle) pairs covered: "
          f"{len({(x['notion'], x['angle']) for x in kept} & asked)}/{len(asked)}")
    missing = sorted(asked - {(x["notion"], x["angle"]) for x in kept})
    if missing:
        print("still to write (notion, angle):", missing)


def cmd_load(a):
    """A copy of the served cache plus the reviewed new questions, never the served database itself:
    build/notions/merged.sqlite. Old questions get the (notion, angle) on which both taggers agreed; new ones come with theirs.
    Then the notion x angle matrix of the result."""
    import shutil
    S = server()
    dst = OUT / "merged.sqlite"
    shutil.copy(OUT / "live.sqlite", dst)
    topics = {t["id"]: t for t in S.Topics(Path("topics")).all().values()}
    store = S.Store(str(dst))
    tagged = added = 0
    for tid, (n, have) in agreed().items():                           # 1. old questions: label them
        A_, B_ = load_tags(tid, "A"), load_tags(tid, "B")
        for qid in set(A_) & set(B_):
            if A_[qid] == B_[qid] and A_[qid][0] > 0:
                row = store.db.execute("SELECT json FROM q WHERE id=?", (qid,)).fetchone()
                if row:
                    q = json.loads(row[0]); q["notion"] = n["notions"][A_[qid][0] - 1]["name"][:160]; q["angle"] = A_[qid][1]
                    store.db.execute("UPDATE q SET json=? WHERE id=?", (json.dumps(q, ensure_ascii=False), qid)); tagged += 1
    store.db.commit()
    cells = collections.defaultdict(set)                              # (topic, notion name) -> angles
    for tid, (n, have) in agreed().items():
        for k, ang in have.items():
            cells[(tid, n["notions"][k - 1]["name"][:160])] |= ang
    for wf in sorted((OUT / "w").glob("*.luna.json")):                # 2. new questions that a reviewer accepted
        rf = OUT / "r" / wf.name
        has_r2 = any((OUT / "r2").glob(f"{wf.name[:-5]}*.json"))
        if not rf.exists() and not has_r2:
            continue
        ok = {v["id"] for v in json.loads(rf.read_text())["verdicts"] if v["ok"]} if rf.exists() else set()
        w = json.loads(wf.read_text()); tid = w["topic"]
        r2s = sorted((OUT / "r2").glob(f"{wf.name[:-5]}*.json"))
        if r2s:                   # the stronger reviewer decides alone (the free one solves maths badly): its blind answer must match the key
            keyed = {x["q"]["id"]: x["q"] for x in w["kept"]}
            ok = set()            # a question nobody has judged is not loaded
            for r2f in r2s:
                r2 = json.loads(r2f.read_text())
                for v in r2["verdicts"]:
                    q = keyed.get(v["id"])
                    if q and v["ok"] and (q["type"] == "input" or sorted(r2.get("answers", {}).get(v["id"], [])) == sorted(q["correct"])):
                        ok.add(v["id"])
        n = json.loads((OUT / "n" / f"{tid}.json").read_text())
        qs = []
        for x in w["kept"]:
            if x["q"]["id"] in ok:
                q = dict(x["q"]); q["notion"] = n["notions"][x["notion"] - 1]["name"][:160]; q["angle"] = x["angle"]
                qs.append(q)
        for q in store.add(topics[tid], qs):
            added += 1; cells[(tid, q["notion"])].add(q["angle"])
    D.write(OUT / "cells.json", json.dumps({f"{t}|{n}": sorted(g) for (t, n), g in cells.items()}, ensure_ascii=False))
    print(f"{tagged} old questions labelled, {added} new questions added -> {dst}")
    per = collections.defaultdict(lambda: [0, 0, collections.Counter()])
    for tid, (n, _) in agreed().items():
        for x in n["notions"]:
            c = per[n["course"]]; got = cells.get((tid, x["name"][:160]), set())
            c[0] += 1; c[1] += len(got) >= 3
            for g in got: c[2][g] += 1
    for course, (tot, solid, ang) in per.items():
        print(f"{course}: {tot} notions, solid (>=3 angles) {solid} = {100 * solid // max(1, tot)}%; cells {dict(ang)}")


def cmd_blind(a):
    """What a reviewer sees: the questions without their keys (build/notions/blind/<topic>.json), so that the answer is given
    before the key is known. The keys stay in w/<topic>.luna.json."""
    delta = a.only == "delta"        # only what no second review has judged yet, into blind2/ (its verdicts go to r2/<id>.luna.b.json)
    d = OUT / ("blind2" if delta else "blind"); d.mkdir(parents=True, exist_ok=True)
    n = 0
    for wf in sorted((OUT / "w").glob("*.luna.json")):
        w = json.loads(wf.read_text())
        judged = set()
        for r2 in (OUT / "r2").glob(f"{wf.name[:-5]}*.json"):
            judged |= {v["id"] for v in json.loads(r2.read_text())["verdicts"]}
        if delta:
            w = dict(w, kept=[x for x in w["kept"] if x["q"]["id"] not in judged])
        if not w["kept"]:
            continue
        qs = [dict(id=x["q"]["id"], angle=x["angle"], type=x["q"]["type"], prompt=x["q"]["prompt"],
                   **({"options": x["q"]["options"]} if "options" in x["q"] else {}), **({"context": x["q"]["context"]} if "context" in x["q"] else {}))
              for x in w["kept"]]
        D.write(d / wf.name, json.dumps(dict(topic=w["topic"], fiche=str(next(Path("topics").glob(f"*/{w['topic']}.md"))), questions=qs),
                                         ensure_ascii=False, indent=1))
        n += len(qs)
    print(n, "questions in", len(list(d.glob("*.json"))), "files in", d)


def cmd_needs(a):
    """After `load`: per notion, how many more angles it needs to reach 3, and which are still free. Writes build/notions/req/<id>.json
    again (same shape) with only those requests, so a second round of writers is aimed at the real gaps."""
    cells = {tuple(k.split("|", 1)): set(v) for k, v in json.loads((OUT / "cells.json").read_text()).items()}
    order = ["why", "app", "dis", "lim", "int", "def"]
    tot = collections.Counter()
    for tid, (n, have) in agreed().items():
        if not re.search(a.only or SCOPE, f"{n['course']}/{tid}"):
            continue
        reqs, notions = [], []
        for k, x in enumerate(n["notions"], 1):
            got = cells.get((tid, x["name"][:160]), set())
            notions.append(dict(n=k, name=x["name"], gloss=x["gloss"], has=sorted(got)))
            for g in [g for g in order if g not in got][:max(0, 3 - len(got))]:
                reqs.append(dict(notion=k, angle=g))
        fiche = next(Path("topics").glob(f"*/{tid}.md"))
        rejected = []             # what the second reviewer refused for this fiche, with its reason: what not to write again
        wf = OUT / "w" / f"{tid}.luna.json"
        if wf.exists():
            by = {x["q"]["id"]: x for x in json.loads(wf.read_text())["kept"]}
            for r2f in sorted((OUT / "r2").glob(f"{tid}.luna*.json")):
                for v in json.loads(r2f.read_text())["verdicts"]:
                    if not v["ok"] and v["id"] in by:
                        rejected.append(dict(angle=by[v["id"]]["angle"], prompt=by[v["id"]]["q"]["prompt"][:200], why=v["why"][:160]))
        D.write(OUT / "req" / f"{tid}.json", json.dumps(dict(topic=tid, course=n["course"], title=meta(fiche.read_text(), "title"), fiche=str(fiche),
                notions=notions, angles={g: ANGLE_HOW[g] for g in ANGLES}, requests=reqs, rejected_before=rejected[:12],
                out=str(OUT / "w" / f"{tid}.luna.json")), ensure_ascii=False, indent=1))
        tot[n["course"]] += len(reqs)
    print(dict(tot), "questions still needed to bring every notion to 3 angles")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["notions", "tag", "matrix", "gaps", "write", "review", "requests", "check", "load", "blind", "needs"])
    ap.add_argument("--only", default=""); ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--taggers", default="AB"); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    globals()["cmd_" + a.cmd](a)
    if D.FAILS:
        sys.exit(f"{len(D.FAILS)} failure(s), see FAIL lines above")
