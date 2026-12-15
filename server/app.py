#!/usr/bin/env python3
"""quiz-cpes backend. Python stdlib only.

Serves topic files and generates questions on demand through an OpenAI-compatible endpoint
(the fleet AI router, USI_AI_URL). Questions are validated, then cached per topic content hash.

  GET  /quiz/health
  GET  /quiz/topics              course -> topics tree
  GET  /quiz/topics/<id>         the study file of one topic
  POST /quiz/grade               {"topic", "id", "answer"} -> {ok, close, score, method, expected}
  POST /quiz/verdict             {"items": [{"topic", "id", "ok"}]} -> {"text": short paragraph on what to study}
  POST /quiz/questions           {"topic": id, "n": 5, "difficulty": "moyen", "seen": [question ids]} -> NDJSON, one line per
                                 question as soon as it exists ({"question": ...}), then {"done": true} or {"error": ...}
  GET  /*                        the built front end (QUIZ_STATIC), SPA fallback

Question (what the client receives):
  {id, type: single|multiple|input, prompt, options?, correct?: [index], accept?: [str],
   explanation, evidence: {quote, page}, context?: [str], figure?: sanitized <svg>}
`context` is the material a question is about (lines of the fiche shown with the question, never the answer).
`prompt`, `options`, `explanation` may contain Markdown-lite and LaTeX ($..$, $$..$$).

Config (env): QUIZ_TOPICS, QUIZ_DB, QUIZ_AI_URL (default USI_AI_URL), QUIZ_MODEL, QUIZ_STATIC, PORT,
  QUIZ_EMBED_MODEL (+ QUIZ_EMBED_URL, QUIZ_EMBED_OK, QUIZ_EMBED_CLOSE): embedding model for grading free-text answers;
  without it free-text answers are graded by text match only.
"""
import functools, gzip, hashlib, ipaddress, json, math, os, random, re, sqlite3, sys, threading, time, unicodedata, urllib.request, urllib.error
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROMPT_VERSION = "8"     # also CHECKS in src/store.ts: the browser replays only cards checked by this version
MAX_N = 10
GEN_BATCH = 6
SVG_MAX = 8000
GEN_TIMEOUT = 240

# ------------------------------------------------------------------ topics
FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def parse_topic(path: Path):
    text = path.read_text(encoding="utf-8")
    m = FM.match(text)
    if not m:
        raise ValueError(f"{path}: no frontmatter")
    meta = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        meta[k.strip()] = v.strip()
    body = text[m.end():]
    pages = json.loads(meta.get("pages", "[0,0]"))
    return {
        "id": meta["id"], "title": meta["title"].strip('"'), "course": meta["course"],
        "source": meta["source"].strip('"'), "pages": pages,
        "concepts": json.loads(meta.get("concepts", "[]")), "tokens_est": int(meta.get("tokens_est", 0)),
        "body": body, "sha": hashlib.sha256(text.encode()).hexdigest()[:16],
    }


class Topics:
    def __init__(self, root: Path):
        self.root, self._cache, self._stamp, self.rev = root, {}, None, 0

    def all(self):
        files = sorted(self.root.rglob("*.md"))
        stamp = [(str(f), f.stat().st_mtime_ns) for f in files]
        if stamp != self._stamp:
            fresh = {}
            try:
                for f in files:
                    t = parse_topic(f)
                    fresh[t["id"]] = t
            except (ValueError, KeyError, OSError) as e:
                if not self._cache:
                    raise                        # at startup a malformed topic file is a loud refusal
                print(f"topics: keeping the previous set, {e}", file=sys.stderr, flush=True)
                return self._cache
            self._cache, self._stamp = fresh, stamp      # one reference swap: readers never see a half-built dict
            self.rev += 1                                # what the cached /quiz/topics and /quiz/coverage bodies depend on
        return self._cache


# ------------------------------------------------------------------ figure sanitizer
SVG_TAGS = {"svg", "g", "line", "rect", "circle", "ellipse", "path", "polyline", "polygon",
            "text", "tspan", "defs", "marker", "title"}
SVG_ATTRS = {"viewBox", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height",
             "d", "points", "fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
             "stroke-linejoin", "font-size", "font-weight", "font-style", "text-anchor",
             "dominant-baseline", "font-family", "transform", "id", "marker-end", "marker-start", "markerWidth",
             "markerHeight", "refX", "refY", "orient", "opacity", "fill-opacity", "xmlns", "preserveAspectRatio"}
SAFE_VALUE = re.compile(r"[A-Za-z0-9 #.,%()\-+_]*\Z")     # no : ; / quotes, so no scheme, no style, no external url
NUMERIC = re.compile(r"[-+0-9.,eE ]*\Z")
NUMERIC_ATTRS = {"viewBox", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "points",
                 "stroke-width", "stroke-dasharray", "font-size", "markerWidth", "markerHeight", "refX", "refY",
                 "opacity", "fill-opacity"}
FONT_FAMILY = re.compile(r"[A-Za-z ,\-]{1,60}\Z")
URL_REF = re.compile(r"url\(\s*#[A-Za-z0-9_-]+\s*\)")
SVG_NS = "{http://www.w3.org/2000/svg}"


def sanitize_svg(src: str) -> str:
    """Return a clean <svg> string or raise ValueError. Whitelist only; anything else refuses."""
    if len(src) > SVG_MAX:
        raise ValueError("svg too large")
    root = ET.fromstring(src)                 # XML errors raise; entities/DTDs are not expanded by ET
    if "<!" in src:
        raise ValueError("svg may not contain DOCTYPE/CDATA/comments")
    if root.tag not in ("svg", SVG_NS + "svg"):
        raise ValueError("root must be svg")
    if "viewBox" not in root.attrib:
        raise ValueError("svg needs a viewBox")

    uid = hashlib.sha256(src.encode()).hexdigest()[:6]
    ids = {e.attrib["id"] for e in root.iter() if "id" in e.attrib}

    def clean(el, depth=0):
        if depth > 8:
            raise ValueError("svg too deep")
        tag = el.tag.replace(SVG_NS, "")
        if tag not in SVG_TAGS:
            raise ValueError(f"svg tag not allowed: {tag}")
        el.tag = tag
        for k in list(el.attrib):
            v = el.attrib[k]
            if k not in SVG_ATTRS:
                raise ValueError(f"svg attribute not allowed: {k}")
            v2 = URL_REF.sub("", v)
            if k in NUMERIC_ATTRS and not NUMERIC.match(v):
                raise ValueError(f"svg attribute {k} must be numeric")
            if k == "stroke-dasharray" and len(re.split(r"[ ,]+", v.strip())) > 8:
                raise ValueError("svg dasharray too long")
            if k == "font-family" and not FONT_FAMILY.match(v):
                raise ValueError("svg font-family not allowed")
            if k != "font-family" and (not SAFE_VALUE.match(v2) or "url(" in v2.lower() or "javascript" in v.lower()):
                raise ValueError(f"svg value not allowed in {k}")
            if k == "id":                       # ids live in the page's DOM: namespace them, never let a figure clobber one
                el.attrib[k] = f"fig{uid}-{v}"
            elif "url(#" in v:
                el.attrib[k] = URL_REF.sub(lambda m: f"url(#fig{uid}-{m.group(0)[5:-1].strip().lstrip('#')})", v)
                if any(m.group(0)[5:-1].strip().lstrip("#") not in ids for m in URL_REF.finditer(v)):
                    raise ValueError("svg references an unknown id")
        if tag not in ("text", "tspan", "title") and (el.text or "").strip():
            raise ValueError("stray text in svg")
        for c in el:
            clean(c, depth + 1)

    clean(root)
    root.attrib.pop("width", None); root.attrib.pop("height", None)
    root.set("xmlns", "http://www.w3.org/2000/svg")
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="unicode")


# ------------------------------------------------------------------ question validation
def norm(s: str) -> str:
    """Comparison form for quotes: insensitive to list bullets, page markers, markdown, $ delimiters,
    doubled backslashes (models re-escape LaTeX) and whitespace; sensitive to every word and symbol."""
    s = re.sub(r"(?m)^\s*[-*]\s+", " ", s.lower())
    s = re.sub(r"\(p\.\s*\d+(?:\s*[-–,]\s*\d+)*\)", "", s)
    s = re.sub(r"\\+", lambda m: "\\", s)
    return re.sub(r"[\s$*_`#>\[\]]+", "", s)


REF_RE = re.compile(r"fait\s+à\s+retenir|cette\s+section|cette\s+fiche|la\s+fiche|ce\s+cours|dans\s+le\s+cours|ce\s+passage|le\s+texte|diapositives?|les\s+diapos|ci-dessus|cette\s+question|sur\s+lesquels?\s+porte", re.I)
VISUAL_RE = re.compile(r"\b(?:fig\.|(?:figures?|sch[ée]mas?|graphiques?|diagrammes?|courbes?|tableaux?|illustrations?|cartes?)\b)", re.I)
VISUAL_REFERENCE_RE = re.compile(
    r"\b(?:figures?|fig\.|sch[ée]mas?|graphiques?|diagrammes?|courbes?|tableaux?|illustrations?|cartes?)"
    r"\s*(?:n[°º]\s*)?\d+\b"
    r"|\b(?:figures?|sch[ée]mas?|graphiques?|diagrammes?|courbes?|tableaux?|illustrations?|cartes?)"
    r"\s+(?:ci-dessous|ci-contre|joint(?:e)?|fourni(?:e)?)"
    r"|\b(?:selon|d['’]apr[èe]s|sur|dans|voir|en observant|[àa] partir de)\s+"
    r"(?:(?:l[ea]s?|ce(?:tte)?|du|des|aux)\s+|l['’])?"
    r"(?:figures?|sch[ée]mas?|graphiques?|diagrammes?|courbes?|tableaux?|illustrations?|cartes?)\b", re.I)
# Lines and questions about how a document is organised (an exam's points, question numbers, instructions, duration),
# not about the course. Fiches made from exam and exercise statements contain such lines; nothing may be asked on them.
ADMIN_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*points?\b(?!\s*(?:d['’]|de\b|du\b|des\b))|\bpoints\s+par\s+question|\bbar[èe]me\b"
    r"|\bQ\s?\d{1,2}(?:\s?[a-h])?(?=\s*[(:;,)]|\s*$|\s+[a-h](?:\s|[;,.)]|$))|\b(?:questions?|exercices?)\s+(?:n[°º]\s*)?\d"
    r"|\bcopies?\s+s[ée]par[ée]es|\bmin(?:utes)?\s+conseill[ée]es|\b(?:dur[ée]e|date)\s+de\s+l['’](?:examen|[ée]preuve)"
    r"|\b(?:terme|notion)\s+[àa]\s+d[ée]finir\b", re.I)
META_RE = re.compile(
    ADMIN_RE.pattern +
    r"|\bcombien\s+de\s+points\s+(?:vaut|valent|rapporte|rapportent|compte)"
    r"|\bl['’]examen\s+(?:final|du\s+\d|de\s+l['’]UE)|\bcet\s+examen\b"
    r"|\bcet\s+exercice\b|\bl['’]exercice\s+(?:n[°º]\s*)?\d|\bl['’](?:exercice|[ée]nonc[ée])\s+(?:demande|propose|pr[ée]cise)|\bdemande\s+l['’](?:exercice|[ée]nonc[ée])\b"
    r"|\b(?:doit-on|faut-il|demande-t-on|est-il\s+demand[ée])(?:\W+\w+){0,3}?\W+(?:extraire|r[ée]diger|envisager|traiter|r[ée]pondre|consacrer)\b", re.I)
# A question about one study, experiment, data set or exercise needs that material shown (context or figure).
MATERIAL_RE = re.compile(
    r"\b(?:cette|cet|ces)\s+(?:[ée]tudes?|exp[ée]riences?|exercices?|documents?|articles?|donn[ée]es|mesures|r[ée]sultats|"
    r"[ée]chantillons?|phylog[ée]nies?|arbres?|figures?|graphiques?|tableaux?|courbes?|cartes?)\b"
    r"|\b(?:le|du|au|dans\s+le)\s+(?:document|texte\s+[ée]tudi[ée])\b|\bl['’]article\b", re.I)
# A line that describes a numbered figure or table, or any line of a Schémas section. A question answered only by such
# lines is about that figure: without the figure itself it would test a caption, so it needs the material shown.
FIGURE_LINE_RE = re.compile(r"\b(?:figures?|fig\.|tableaux?)\s*(?:n[°º]\s*)?\d", re.I)


def figure_lines(body: str) -> set:
    """norm() of every line in a Schémas section or that describes a figure or a table."""
    out, in_schemas = set(), False
    for l in body.split("\n"):
        if l.startswith("#"):
            in_schemas = bool(re.match(r"#+\s*Sch[ée]mas", l, re.I))
            continue
        text = re.sub(r"^\s*[-*•]\s*", "", l).strip()
        if text and (in_schemas or FIGURE_LINE_RE.search(text)):
            out.add(norm(text))
    return out
FOREIGN_RE = re.compile("[\u0400-\u04ff\u0590-\u06ff\u0e00-\u0e7f\u3000-\u9fff\uac00-\ud7af]")
PLACEHOLDER_RE = re.compile(r"^\s*(réponse|réponses|fausse|bonne|erreur|option|proposition)\s*\d*\s*$|<[^>]{0,40}>", re.I)


def run_copied(prompt: str, quote: str, k: int = 8) -> bool:
    """True when the question reuses k consecutive words of the quote: it asks to recognise the sentence, not to understand it."""
    # norm() removes whitespace for exact quote matching; it has no word boundaries.
    p, qw = words(prompt).split(), words(quote).split()
    grams = {tuple(qw[i:i + k]) for i in range(len(qw) - k + 1)}
    return any(tuple(p[i:i + k]) in grams for i in range(len(p) - k + 1))


def validate(q: dict, topic: dict):
    """Return a clean question or raise ValueError naming the first problem."""
    t = q.get("type")
    if t not in ("single", "multiple", "input"):
        raise ValueError(f"type {t!r}")
    prompt = str(q.get("prompt", "")).strip()
    expl = str(q.get("explanation", "")).strip()
    if len(prompt) < 12 or not expl:
        raise ValueError("prompt/explanation missing")
    if FOREIGN_RE.search(prompt + expl + json.dumps(q.get("options") or q.get("accept") or [], ensure_ascii=False)):
        raise ValueError("text in another script")
    ev0 = q.get("evidence") or {}
    if any(run_copied(prompt, str(x.get("quote", ""))) for x in [ev0, *(ev0.get("more") or [])] if isinstance(x, dict)):
        raise ValueError("question copies the quote")
    if any(len(re.findall(r"(?<!\\)\$", str(x))) % 2 for x in [prompt, *(q.get("options") or [])]):
        raise ValueError("unbalanced maths delimiter")
    plain = unicodedata.normalize("NFC", prompt).replace("\u00a0", " ")
    if REF_RE.search(plain):
        raise ValueError("question depends on seeing the fiche")
    if META_RE.search(plain):
        raise ValueError("question about a document's organisation, not the course")
    ev = q.get("evidence") or {}
    quote = str(ev.get("quote", "")).strip()
    nq = norm(quote)
    if not 12 <= len(quote) <= 300 or len(re.sub(r"\W", "", nq)) < 15:
        raise ValueError("evidence quote has no substance or is too long")
    if nq not in norm(topic["body"]):
        raise ValueError(f"evidence quote is not verbatim in the topic file: {quote[:90]!r}")
    if ADMIN_RE.search(quote):
        raise ValueError("evidence is a line about a document's organisation")
    page = ev.get("page")
    if isinstance(page, bool) or not (page is None or isinstance(page, int) or (isinstance(page, str) and len(page) <= 20)):
        raise ValueError("evidence page must be an integer, a short string or null")
    if len(prompt) > 700 or len(expl) > 900:
        raise ValueError("prompt or explanation too long")
    out = {"type": t, "prompt": prompt, "explanation": expl, "evidence": {"quote": quote, "page": page}}
    more = [{"quote": m["quote"], "page": m.get("page")} for m in ev.get("more") or []
            if isinstance(m, dict) and isinstance(m.get("quote"), str) and len(m["quote"]) <= 300 and norm(m["quote"]) in norm(topic["body"])]
    if more:
        out["evidence"]["more"] = more[:2]
    ctx = q.get("context") or []
    if not isinstance(ctx, list) or len(ctx) > 3 or not all(isinstance(x, str) and 20 <= len(x.strip()) <= 300 for x in ctx):
        raise ValueError("context must be 0-3 lines of 20-300 characters")
    ctx = list(dict.fromkeys(x.strip() for x in ctx))
    proofs = {norm(x["quote"]) for x in [out["evidence"], *out["evidence"].get("more", [])]}
    for x in ctx:
        nx = norm(x)
        if nx not in norm(topic["body"]):
            raise ValueError("context is not verbatim in the topic file")
        if ADMIN_RE.search(x):
            raise ValueError("context is a line about a document's organisation")
        if any(nx in p or p in nx for p in proofs):
            raise ValueError("context shows the line that holds the answer")
    if ctx:
        out["context"] = ctx
    if t in ("single", "multiple"):
        opts = q.get("options")
        if not isinstance(opts, list) or not 3 <= len(opts) <= 6 or not all(isinstance(o, str) and o.strip() for o in opts):
            raise ValueError("options must be 3-6 non-empty strings")
        if len({norm(o) for o in opts}) != len(opts):
            raise ValueError("duplicate options")
        if any(PLACEHOLDER_RE.search(str(o)) for o in opts):
            raise ValueError("placeholder option")
        if any(len(o) > 300 for o in opts):
            raise ValueError("option too long")
        c = q.get("correct")
        if not isinstance(c, list) or not c or not all(type(i) is int and 0 <= i < len(opts) for i in c) \
                or len(set(c)) != len(c):
            raise ValueError("correct must be distinct valid indices")
        np_ = norm(prompt)
        if any(len(norm(opts[i])) >= 10 and norm(opts[i]) in np_ for i in c):
            raise ValueError("a correct option is quoted in the question itself")
        if t == "single" and len(c) != 1:
            raise ValueError("single needs exactly one correct index")
        if t == "multiple" and not 2 <= len(c) < len(opts):
            raise ValueError("multiple needs 2..n-1 correct indices")
        out.update(options=[o.strip() for o in opts], correct=sorted(c))
    else:
        acc = q.get("accept")
        if not isinstance(acc, list) or not 1 <= len(acc) <= 20 or not all(isinstance(a, str) and 0 < len(a.strip()) <= 80 for a in acc):
            raise ValueError("input needs 1-20 accepted answers of at most 80 characters")
        out["accept"] = [a.strip() for a in acc]
    if ctx:
        shown = norm(" ".join(ctx))
        right = [out["options"][i] for i in out["correct"]] if "options" in out else out["accept"]
        raw = " ".join(ctx).lower()
        if any((len(norm(a)) >= 4 and norm(a) in shown) or (re.search(r"\d", a) and re.search(
                r"(?<![\w.,])" + re.escape(a.strip().lower()) + r"(?![\w]|[.,]\d)", raw)) for a in right):
            raise ValueError("context gives the answer away")
    fig = q.get("figure")
    if fig and VISUAL_RE.search(prompt):
        out["figure"] = sanitize_svg(str(fig))      # a bad figure rejects the question
    if VISUAL_REFERENCE_RE.search(prompt) and "figure" not in out and "context" not in out:
        raise ValueError("question refers to a visual that is not attached")
    if MATERIAL_RE.search(plain) and "figure" not in out and "context" not in out:
        raise ValueError("question refers to material that is not shown")
    figs = figure_lines(topic["body"])
    if "figure" not in out and "context" not in out and all(
            any(norm(x["quote"]) in f for f in figs) for x in [out["evidence"], *out["evidence"].get("more", [])]):
        raise ValueError("answer comes from a figure that is not shown")
    angle, notion = q.get("angle"), q.get("notion")
    if angle is not None:
        if angle not in ANGLES:
            raise ValueError("angle must be one of " + ", ".join(ANGLES))
        out["angle"] = angle
    if notion is not None:
        if not isinstance(notion, str) or not 3 <= len(notion.strip()) <= 160:
            raise ValueError("notion must be a name of 3-160 characters")
        out["notion"] = notion.strip()
    # The browser also replays saved cards; it replays only questions that passed the checks of this version.
    out["checked"] = PROMPT_VERSION
    out["id"] = hashlib.sha256((topic["sha"] + norm(prompt)).encode()).hexdigest()[:12]
    return out


# The way a notion is questioned: recognise / why / apply / distinguish / limits / interpret. A notion asked under several
# angles is what lets a student untangle it; a question without an angle is a plain recall question of the old bank.
ANGLES = ("def", "why", "app", "dis", "lim", "int")


def line_key(q: dict):
    """What makes two questions the same use of the course: the line that answers them and the angle they take on it."""
    return (norm(q["evidence"]["quote"]), q.get("angle"))


def notion_key(q: dict) -> str:
    return q.get("notion") or norm(q["evidence"]["quote"])


def pick_series(pool, seen, n, revisit=()):
    """The n questions of a series, greedily: first the notions the student just missed (under another angle than the one
    missed), then fiches not yet in the series (when the pool spans several), then notions not yet in it, then angles not yet in it, then the
    order of the pool. Never two questions
    on the same line under the same angle, nor two that ask the same thing."""
    revisit = set(revisit)
    missed = [q for q in pool if q["id"] in revisit]
    want = {notion_key(q): {x.get("angle") for x in missed if notion_key(x) == notion_key(q)} for q in missed}
    left = [q for q in pool if q["id"] not in seen]
    chosen, keys = [], set()
    by_notion, by_angle, by_topic = {}, {}, {}
    while left and len(chosen) < n:
        def rank(iq):
            i, q = iq
            nk, an = notion_key(q), q.get("angle")
            return (0 if nk in want and an not in want[nk] else 1 if nk in want else 2, by_topic.get(q.get("topic"), 0),
                    by_notion.get(nk, 0), by_angle.get(an, 0), i)
        q = None
        for _, cand in sorted(((rank(iq), iq[1]) for iq in enumerate(left)), key=lambda x: x[0]):
            # the cheap test first, the word-by-word one only for the few best candidates
            if line_key(cand) not in keys and not any(same_question(cand, c) for c in chosen):
                q = cand
                break
        if q is None:
            break
        chosen.append(q); keys.add(line_key(q))
        by_notion[notion_key(q)] = by_notion.get(notion_key(q), 0) + 1
        by_topic[q.get("topic")] = by_topic.get(q.get("topic"), 0) + 1
        by_angle[q.get("angle")] = by_angle.get(q.get("angle"), 0) + 1
        left = [x for x in left if x["id"] != q["id"]]
    return chosen


# ------------------------------------------------------------------ generation
SYSTEM = """Tu écris des questions d'entraînement pour un étudiant en classe préparatoire scientifique (CPES, ENS), \
à partir d'UNE fiche de cours. Tu réponds uniquement par un objet JSON. Tu n'utilises que le contenu de la fiche."""

USER = """Fiche de cours (titre : {title}) :
<<<
{body}
>>>

Écris {n} questions variées en français, sans jamais recopier la bonne réponse dans l'énoncé : compréhension, application, piège classique, calcul ou lecture de figure \
quand la fiche s'y prête. Mélange les types. Évite ces questions déjà posées :
{avoid}

Réponds par UN objet JSON : {{"questions":[ ... ]}}. Chaque question :
- "type": "single" (une seule bonne réponse) | "multiple" (plusieurs bonnes réponses) | "input" (réponse courte)
- "prompt": l'énoncé. Markdown léger (**gras**, *italique*, `code`) et mathématiques LaTeX entre $...$ (en ligne) \
ou $$...$$ (affiché) sont autorisés. Pour une formule, écris du vrai LaTeX, par exemple $\\\\frac{{a}}{{b}}$ \
(dans le JSON, chaque antislash est doublé).
- "options": 3 à 6 propositions plausibles (single/multiple seulement), "correct": liste des indices (à partir de 0) des \
bonnes propositions (single : un seul indice ; multiple : au moins 2 mais pas toutes)
- "accept": pour "input", liste des formulations acceptées (courtes, en minuscules)
- "explanation": 1 à 3 phrases qui expliquent pourquoi, sans répéter la réponse seule
- "evidence": {{"quote": "<passage COPIÉ MOT POUR MOT de la fiche qui justifie la réponse, 12 à 200 caractères>", \
"page": <numéro de page cité dans la fiche ou null>}}
- "context" : [] pour une question de cours. Pour une question sur un cas précis de la fiche (étude, expérience, données, \
exercice, figure) : 1 à 3 phrases de la fiche, COPIÉES MOT POUR MOT, qui présentent ce cas sans donner la réponse ; \
elles sont affichées avec la question. Jamais de question sur l'organisation d'un document (points, barème, numéros de \
questions, consignes, durée d'un examen).
- "figure" (facultatif, quand un schéma aide vraiment) : un petit <svg> propre. Autorisé : svg avec viewBox, \
g, line, rect, circle, ellipse, path, polyline, polygon, text, defs, marker ; attributs de dessin usuels. \
Pas de script, pas de style, pas de lien externe. Largeur utile 300 à 400, texte lisible (font-size 12 ou plus). \
La figure doit être cohérente avec l'énoncé. Si tu n'es pas sûr de la dessiner correctement, n'en mets pas."""


# For small-context models (the fleet's LFM3): shorter, one worked example, no figures.
USER_SMALL = """Cours : {course}
Notions de la fiche : {concepts}
Fiche de cours (titre : {title}) :
<<<
{body}
>>>

À partir de cette fiche, écris {n} questions de QCM en français pour un étudiant ({mix}).
Niveau demandé : {level}
Pour CHAQUE question, écris les champs dans cet ordre :
1. "quote" : la phrase de la fiche qui contient le fait sur lequel porte la question (tu ne peux choisir que parmi les phrases de la fiche) ;
2. "question" : une question complète sur ce fait, qui se comprend SANS la fiche sous les yeux (jamais « cette section », « le fait à retenir », « la fiche », « le texte »). Elle commence par un mot interrogatif (Quel, Quelle, Quels, Combien, Pourquoi, Comment, Que, À quoi, Dans quel cas) et finit par « ? ». Elle ne contient pas la réponse ;
3. "answer" : la bonne réponse, courte (moins de 12 mots) ;
4. "wrong" : 3 fausses réponses plausibles, courtes, différentes entre elles et de la bonne réponse ;
5. "why" : une phrase qui explique la bonne réponse.
Pour le type "multiple", remplace "answer" par "answers" (2 bonnes réponses) et donne 2 fausses réponses dans "wrong". Pour le type "input", pas de "wrong" : "answer" est un mot, un nombre ou une courte expression. Mathématiques en LaTeX entre $...$ si utile (antislash doublé dans le JSON).
Chaque question porte sur un fait DIFFÉRENT de la fiche. Questions déjà posées, à ne pas répéter : {avoid}
Interroge sur le COURS : définitions, mécanismes, propriétés, méthodes, résultats, et raisonnements qui les appliquent. Jamais sur : \
l'organisation d'un cours ou d'un examen (points, barème, numéros de questions, consignes, durée, programme, objectifs, bibliothèque \
ou site à utiliser) ; un auteur, un article ou une date de publication en tant que tels ; les données, noms d'échantillons ou étapes \
d'un exercice, d'un TD ou d'un TP ; une valeur ou une étiquette lue sur une figure ; un détail d'affichage d'un logiciel ; un \
organisme ou un cas montré seulement comme illustration.
"context" : une question sur un cas précis de la fiche (une étude, une expérience, des données, un exercice, une figure) doit \
montrer ce cas : mets dans "context" les 1 à 3 phrases de la fiche qui le présentent, recopiées mot pour mot. Elles sont affichées \
avec la question : elles ne contiennent PAS la réponse et sont différentes des phrases citées comme justification. \
Pour une question de cours, "context" est [].

Réponds par UN objet JSON (remplace chaque <...> par du contenu tiré de LA FICHE ci-dessus) :
{{"questions":[
{{"type":"single","context":[],"quote":"<phrase de la fiche>","question":"<question ?>","answer":"<bonne réponse>","wrong":["<erreur plausible>","<autre erreur plausible>","<troisième erreur plausible>"],"why":"<explication>"}},
{{"type":"multiple","context":[],"quote":"<...>","question":"<question ?>","answers":["<bonne réponse>","<autre bonne réponse>"],"wrong":["<erreur plausible>","<autre erreur plausible>"],"why":"<...>"}},
{{"type":"input","context":[],"quote":"<...>","question":"<question ?>","answer":"<réponse courte>","why":"<...>"}}
]}}"""


NOTE_LINE = re.compile(r"ne signale pas|aucun piège|illisible|texte joint|transcri", re.I)
PAGE_AT_END = re.compile(r"\s*\(p\.(\d+)(?:\s*[-–]\s*\d+)?\)\s*[.;]?\s*$")


def candidates(text: str, cap: int = 220):
    """The lines of a window a model may quote, cleaned of bullets and page marks -> {quote: page}. Quotes taken from
    this list are verbatim by construction."""
    out = {}
    for l in text.split("\n"):
        l = l.strip()
        if not l or l.startswith("#"):
            continue
        page = None
        l = re.sub(r"^[-*•]\s*", "", l)
        m = PAGE_AT_END.search(l)
        if m:
            page, l = int(m.group(1)), l[:m.start()].strip()
        if NOTE_LINE.search(l) or ADMIN_RE.search(l) or len(re.sub(r"[\W\d_]", "", re.sub(r"\$[^$]*\$", "", l))) < 20:
            continue            # working notes, and lines that are mostly formula (no words to ask about)
        if 30 <= len(l) <= 280 and l not in out:
            out[l] = page
        if len(out) >= cap:
            break
    return out


TYPES = {1: ["single"], 2: ["single", "input"], 3: ["single", "multiple", "input"]}


def schema_small(n: int, quotes, fact: bool = False, mode: str = "line"):
    """JSON schema for llama.cpp's grammar-constrained decoding. Question i has a FIXED type; counts of right and wrong answers
    are exact; evidence lines are an enum of real lines of the fiche, so they are verbatim by construction. Modes:
    line  - one line chosen first, from the question's own slice (a batch cannot repeat itself);
    link  - 2 or 3 lines of its slice chosen first, for questions that relate facts;
    after - the question is written from the whole fiche, then 1 to 3 supporting lines are cited."""
    quotes = list(quotes)
    n = max(1, min(n, len(quotes))) if len(quotes) >= 3 else n
    kinds = TYPES.get(n) or [("single", "single", "multiple", "input")[i % 4] for i in range(n)]
    s_ = lambda lo, hi: {"type": "string", "minLength": lo, "maxLength": hi}
    wrong = lambda k: {"type": "array", "minItems": k, "maxItems": k, "items": s_(1, 120)}
    arr = lambda items, lo, hi: {"type": "array", "minItems": lo, "maxItems": hi, "items": items}
    per = max(1, len(quotes) // n)
    enum = len(quotes) >= 3

    def obj(i, kind):
        group = quotes[i * per:(i + 1) * per] if i < n - 1 else quotes[i * per:]
        line = {"enum": group} if group and enum else s_(30, 250)
        extra, req = {"single": ({"answer": s_(1, 120), "wrong": wrong(3)}, ["answer", "wrong"]),
                      "multiple": ({"answers": arr(s_(1, 120), 2, 2), "wrong": wrong(2)}, ["answers", "wrong"]),
                      "input": ({"answer": s_(1, 80)}, ["answer"])}[kind]
        pre = {"fact": s_(15, 200)} if fact else {}
        ctx = arr({"$ref": "#/$defs/line"} if mode == "after" else line, 0, 3)
        body = {**pre, "context": ctx, "question": s_(15, 240), **extra, "why": s_(10, 300)}
        if mode == "after":
            body["quotes"] = arr({"$ref": "#/$defs/line"}, 1, 3)
            props = {"type": {"const": kind}, **body}
        elif mode == "link":
            props = {"type": {"const": kind}, "quotes": arr(line, min(2, len(group) or 1) if enum else 2, 3), **body}
        else:
            props = {"type": {"const": kind}, "quote": line, **body}
        return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
    out = {"type": "object", "additionalProperties": False, "required": ["questions"], "properties": {"questions": {
        "type": "array", "minItems": n, "maxItems": n, "prefixItems": [obj(i, k) for i, k in enumerate(kinds)]}}}
    if mode == "after":
        out["$defs"] = {"line": {"enum": quotes} if enum else s_(30, 250)}
    return out


CTRL = {"\x08": "\\b", "\x0c": "\\f", "\x0b": "\\v", "\t": "\\t", "\r": "\\r", "\n": "\\n"}


def unctrl(x):
    """A model that writes \\frac or \\bar with ONE backslash inside JSON gets a form feed / backspace after decoding.
    Put the backslash sequences back (LaTeX in these short fields never needs a real control character)."""
    if isinstance(x, str):
        return "".join(CTRL.get(c, c) for c in x)
    if isinstance(x, list):
        return [unctrl(i) for i in x]
    if isinstance(x, dict):
        return {k: unctrl(v) for k, v in x.items()}
    return x


def expand(item: dict, rnd=random, pages=None) -> dict:
    """The small-model format (quote, question, answer, wrong) -> the canonical question; options are shuffled here,
    so the model never has to count indices."""
    if not isinstance(item, dict) or "question" not in item:
        return item
    item = unctrl(item)
    t = item.get("type")
    if isinstance(item.get("quotes"), list) and item["quotes"]:
        lines = list(dict.fromkeys(item["quotes"]))
        item = {**item, "quote": lines[0], "also": lines[1:]}
    q = {"type": t, "prompt": str(item["question"]).strip(), "explanation": str(item.get("why") or "").strip(),
         "evidence": {"quote": item.get("quote"), "page": (pages or {}).get(item.get("quote"), item.get("page"))}}
    if item.get("also"):
        q["evidence"]["more"] = [{"quote": x, "page": (pages or {}).get(x)} for x in item["also"]]
    if item.get("context"):
        q["context"] = item["context"]
    if t == "input":
        a = str(item["answer"]).strip()
        q["accept"] = [a]             # matching is case-insensitive; the case is kept for display (LaTeX)
        return q
    good = [str(x).strip() for x in ([item["answer"]] if t == "single" else item["answers"])]
    wrong = [str(x).strip() for x in item["wrong"]]
    opts = [(x, True) for x in good] + [(x, False) for x in wrong]
    rnd.shuffle(opts)
    q["options"] = [o for o, _ in opts]
    q["correct"] = [i for i, (_, ok) in enumerate(opts) if ok]
    return q


# ---- prompt variants (A/B tested with server/ab.py; the default is chosen by QUIZ_PROMPT)
RULES = """Tu écris des questions d'entraînement pour un étudiant en classe préparatoire scientifique (CPES, ENS), à partir d'UNE \
fiche de cours. Tu réponds uniquement par un objet JSON. Tu n'utilises que le contenu de la fiche.

Une bonne question :
- teste la COMPRÉHENSION (pourquoi, conséquence, comparaison, application à un cas ou un calcul simple), pas le simple par cœur d'une phrase ;
- se comprend seule, sans la fiche : elle nomme la notion, l'objet ou le cas dont elle parle ;
- a UNE réponse indiscutable, qui se déduit de la phrase citée ;
- a des fausses réponses qui sont de vraies erreurs d'étudiant (confusion avec une notion voisine, inversion, ordre de grandeur faux), \
de même forme et de même longueur que la bonne réponse. Jamais « toutes les réponses », « aucune », ni de proposition absurde.
À éviter : « Quel est le fait à retenir ? », « Que dit la fiche ? », une question dont l'énoncé contient la réponse, deux questions sur le même fait."""

LEVELS = {
    "facile": "facile : vérifier qu'on connaît les définitions, les termes et les faits centraux de la fiche.",
    "moyen": "moyen : comprendre et appliquer (pourquoi, conséquence, comparaison, cas ou calcul simple).",
    "difficile": "difficile : relier plusieurs faits de la fiche, raisonner sur un cas nouveau, repérer le piège classique.",
}
DEFAULT_LEVEL = "moyen"
_BOYLE = "À température constante, le produit $PV$ est constant : c'est la loi de Boyle-Mariotte"
_GP = "Un gaz parfait obéit à la loi $PV = nRT$"
_REAL = "Un gaz réel s'écarte du modèle à haute pression, car les interactions entre molécules ne sont plus négligeables"


def _ex(kind, lines, fact, question, why, **ans):
    return dict(type=kind, lines=lines, fact=fact, question=question, why=why, **ans)


SHOTS = {   # one worked example per question type and per level, on a subject that is in no course sheet
    "facile": [
        _ex("single", [_GP], "La loi des gaz parfaits.", "Quelle équation décrit l'état d'un gaz parfait ?",
            "C'est l'équation d'état qui définit le modèle.", answer="$PV = nRT$", wrong=["$P = nRTV$", "$PT = nRV$", "$V = nRTP$"]),
        _ex("multiple", [_BOYLE, _GP], "Les grandeurs de la loi.", "Quelles grandeurs apparaissent dans la loi des gaz parfaits ?",
            "La loi relie pression, volume, quantité de matière et température.", answers=["La pression", "La température"],
            wrong=["La masse volumique du récipient", "La vitesse de l'observateur"]),
        _ex("input", [_BOYLE], "Le nom de la loi à température constante.", "Comment s'appelle la loi selon laquelle $PV$ est constant à température constante ?",
            "C'est la loi de Boyle-Mariotte.", answer="Boyle-Mariotte")],
    "moyen": [
        _ex("single", [_BOYLE], "À T constante, P et V varient en sens inverse.",
            "On divise par deux le volume d'un gaz parfait à température constante. Que devient sa pression ?",
            "$PV$ est constant : si $V$ est divisé par 2, $P$ est multipliée par 2.", answer="Elle double",
            wrong=["Elle est divisée par deux", "Elle reste constante", "Elle est multipliée par quatre"]),
        _ex("multiple", [_REAL], "Les limites du modèle.", "Dans quelles situations le modèle du gaz parfait devient-il douteux ?",
            "Les molécules proches interagissent, ce que le modèle néglige.", answers=["Gaz très comprimé", "Molécules très proches les unes des autres"],
            wrong=["Gaz très dilué", "Molécules très éloignées"]),
        _ex("input", [_GP], "Calcul de la quantité de matière.", "Quelle expression donne la quantité de matière $n$ d'un gaz parfait ?",
            "On isole $n$ dans $PV = nRT$.", answer="PV/RT")],
    "difficile": [
        _ex("single", [_BOYLE, _REAL], "Boyle-Mariotte hérite de la limite du gaz parfait.",
            "Pourquoi un piston très comprimé ne suit-il plus la relation $PV$ constant, même à température constante ?",
            "Boyle-Mariotte découle du gaz parfait, qui suppose des molécules sans interaction.",
            answer="Les interactions entre molécules ne sont plus négligeables",
            wrong=["La température n'est plus définie à haute pression", "La quantité de matière diminue", "Le volume devient indépendant de la pression"]),
        _ex("multiple", [_GP, _BOYLE], "Effets combinés sur P.", "Quelles transformations d'un gaz parfait doublent sa pression ?",
            "$P = nRT/V$ : doubler $n$ à $T$ et $V$ fixés, ou diviser $V$ par deux à $n$ et $T$ fixés.",
            answers=["Doubler $n$ à $T$ et $V$ constants", "Diviser $V$ par deux à $n$ et $T$ constants"],
            wrong=["Doubler $V$ à $n$ et $T$ constants", "Diviser $T$ par deux à $n$ et $V$ constants"]),
        _ex("input", [_GP, _BOYLE], "Raisonnement sur T et V.",
            "Un gaz parfait enfermé voit sa température absolue et son volume doubler. Par quel facteur sa pression est-elle multipliée ?",
            "$P = nRT/V$ : les deux doublements se compensent.", answer="1")],
}


def with_fact(user: str) -> str:
    """USER_SMALL plus a short 'fact' field written between the quote and the question: the model decides what it is testing first."""
    user = user.replace('2. "question" :', '2. "fact" : en une phrase de ton cru, le fait précis que la question teste ;\n3. "question" :', 1)
    user = re.sub(r'(?m)^([3-5])\. "(answer|wrong|why)"', lambda m: f'{int(m.group(1)) + 1}. "{m.group(2)}"', user)
    return user.replace('"question":"<question ?>"', '"fact":"<fait testé>","question":"<question ?>"')


QUOTE_RULE = '1. "quote" : la phrase de la fiche qui contient le fait sur lequel porte la question (tu ne peux choisir que parmi les phrases de la fiche) ;'


def with_link(user: str) -> str:
    user = user.replace(QUOTE_RULE, '1. "quotes" : 2 ou 3 phrases de la fiche qui traitent du MÊME sujet ; la question doit les RELIER '
                                    '(cause, conséquence, comparaison, application) ;')
    return re.sub(r'"quote":"<[^>]*>"', '"quotes":["<phrase>","<phrase liée>"]', user)


def with_cite_after(user: str) -> str:
    """The question is written from the whole fiche; the supporting lines are cited at the end. Apply after with_fact."""
    user = user.replace(QUOTE_RULE, '1. choisis d\'abord, en considérant TOUTE la fiche, une idée importante à tester (n\'écris rien pour cette étape) ;')
    user = re.sub(r'(?m)^(6\. "why" : .*)$', lambda m: m.group(1) + '\n7. "quotes" : les 1 à 3 phrases de la fiche qui justifient la réponse.', user)
    user = re.sub(r'"quote":"<[^>]*>",', "", user)
    return re.sub(r'"why":"(<[^>]*>)"', r'"why":"\1","quotes":["<phrase de la fiche>"]', user)


VARIANTS = {
    "base": dict(system=SYSTEM, user=USER_SMALL, shots=False, fact=False, temp=0.3),
    "rules": dict(system=RULES, user=USER_SMALL, shots=False, fact=False, temp=0.3),
    "shots": dict(system=SYSTEM, user=USER_SMALL, shots=True, fact=False, temp=0.3),
    "rules_shots": dict(system=RULES, user=USER_SMALL, shots=True, fact=False, temp=0.3),
    "rules_shots_fact": dict(system=RULES, user=with_fact(USER_SMALL), shots=True, fact=True, temp=0.3),
    "link": dict(system=SYSTEM, user=with_fact(with_link(USER_SMALL)), shots=True, fact=True, temp=0.3, mode="link"),
    "cite_after": dict(system=SYSTEM, user=with_cite_after(with_fact(USER_SMALL)), shots=True, fact=True, temp=0.3, mode="after"),
    "shots_fact": dict(system=SYSTEM, user=with_fact(USER_SMALL), shots=True, fact=True, temp=0.3),
    "rules_shots_hot": dict(system=RULES, user=USER_SMALL, shots=True, fact=False, temp=0.6),
}
DEFAULT_VARIANT = os.environ.get("QUIZ_PROMPT", "cite_after")


def shot_messages(v: dict, user_tpl: str, level: str) -> list:
    """A previous turn showing three good questions of the requested level, in the exact format the variant asks for."""
    if not v["shots"]:
        return []
    mode, out = v.get("mode", "line"), []
    for ex in SHOTS[level]:
        lines = ex["lines"]
        q = {"type": ex["type"]}
        if mode == "line":
            q["quote"] = lines[0]
        elif mode == "link":
            q["quotes"] = lines
        if v["fact"]:
            q["fact"] = ex["fact"]
        q["context"] = []
        q.update({k: ex[k] for k in ("question", "answer", "answers", "wrong", "why") if k in ex})
        if mode == "after":
            q["quotes"] = lines
        out.append(q)
    shot_body = "## Gaz parfait\n" + "\n".join(f"- {x} (p.{p})." for x, p in ((_GP, 3), (_BOYLE, 3), (_REAL, 4)))
    ask = user_tpl.format(course="Thermodynamique", concepts="gaz parfait, Boyle-Mariotte", title="Gaz parfait", body=shot_body,
                          n=3, mix="1 single, 1 multiple, 1 input", level=LEVELS[level], avoid="(aucune)")
    return [{"role": "user", "content": ask}, {"role": "assistant", "content": json.dumps({"questions": out}, ensure_ascii=False)}]


MAX_POOL = 200


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("""CREATE TABLE IF NOT EXISTS q (
                id TEXT PRIMARY KEY, topic TEXT NOT NULL, sha TEXT NOT NULL, ver TEXT NOT NULL,
                json TEXT NOT NULL, ts REAL NOT NULL)""")
            self.db.execute("CREATE INDEX IF NOT EXISTS q_topic ON q(topic, sha, ver)")
            self.db.commit()

    def pool(self, topic, level=DEFAULT_LEVEL):
        with self.lock:
            rows = self.db.execute("SELECT json FROM q WHERE topic=? AND sha=? AND ver=? ORDER BY ts LIMIT ?",
                                   (topic["id"], topic["sha"], f"{PROMPT_VERSION}:{level}", MAX_POOL)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def pool_many(self, topics, level=DEFAULT_LEVEL):
        """The cached questions of several fiches at once, as (topic id, question): one query, only rows of the fiche's current text."""
        sha = {t["id"]: t["sha"] for t in topics}
        ver = f"{PROMPT_VERSION}:{level}"
        with self.lock:
            rows = self.db.execute("SELECT topic, sha, json FROM q WHERE ver=? ORDER BY ts", (ver,)).fetchall()
        kept, count = [], {}
        for tid, h, js in rows:
            if sha.get(tid) == h and count.get(tid, 0) < MAX_POOL:
                count[tid] = count.get(tid, 0) + 1
                kept.append((tid, json.loads(js)))
        return kept

    def get(self, topic, qid):
        with self.lock:
            row = self.db.execute("SELECT json FROM q WHERE id=? AND topic=? AND sha=?", (qid, topic["id"], topic["sha"])).fetchone()
        return json.loads(row[0]) if row else None

    def add(self, topic, qs, level=DEFAULT_LEVEL):
        """One question per primary evidence line and angle of a fiche: a second question on the same line under the same angle is
        not stored, whatever path wrote it (a series would otherwise ask the same thing twice in other words)."""
        ver = f"{PROMPT_VERSION}:{level}"
        with self.lock:
            taken = {line_key(json.loads(j)) for (j,) in self.db.execute(
                "SELECT json FROM q WHERE topic=? AND sha=? AND ver=?", (topic["id"], topic["sha"], ver))}
            stored = []
            for q in qs:
                key = line_key(q)
                if key in taken:
                    continue
                taken.add(key)
                stored.append(q)
                self.db.execute("INSERT OR IGNORE INTO q VALUES (?,?,?,?,?,?)",
                                (q["id"], topic["id"], topic["sha"], ver, json.dumps(q, ensure_ascii=False), time.time()))
            self.db.execute("""DELETE FROM q WHERE topic=? AND sha=? AND ver=? AND id NOT IN
                               (SELECT id FROM q WHERE topic=? AND sha=? AND ver=? ORDER BY ts DESC LIMIT ?)""",
                            (topic["id"], topic["sha"], ver, topic["id"], topic["sha"], ver, MAX_POOL))
            self.db.commit()
        return stored

    def version(self):
        """Changes whenever a question is added or removed: the key of everything computed from the cache."""
        with self.lock:
            return tuple(self.db.execute("SELECT COUNT(*), COALESCE(MAX(ts), 0) FROM q").fetchone())

    def counts(self):
        with self.lock:
            return dict(self.db.execute("SELECT topic, COUNT(*) FROM q WHERE ver LIKE ? GROUP BY topic", (PROMPT_VERSION + ":%",)))

    def cached(self):
        """topic id -> (sha, question) pairs of the current prompt version, every level."""
        with self.lock:
            rows = self.db.execute("SELECT topic, sha, json FROM q WHERE ver LIKE ?", (PROMPT_VERSION + ":%",)).fetchall()
        out = {}
        for tid, sha, js in rows:
            out.setdefault(tid, []).append((sha, json.loads(js)))
        return out

    def purge_stale(self, topics):
        """Questions of topic files that changed or vanished are deleted, not kept around."""
        live = {(t["id"], t["sha"]) for t in topics.values()}
        with self.lock:
            for tid, sha, ver in self.db.execute("SELECT DISTINCT topic, sha, ver FROM q").fetchall():
                if (tid, sha) not in live or ver.split(":")[0] != PROMPT_VERSION or ":" not in ver:
                    self.db.execute("DELETE FROM q WHERE topic=? AND sha=? AND ver=?", (tid, sha, ver))
            self.db.commit()


def window(body: str, chars: int, rnd=random) -> str:
    """A contiguous slice of the fiche that fits the model's context: from a random line, with the section heading above it.
    Questions are still checked against the whole fiche, so the evidence quote only has to exist there."""
    if len(body) <= chars:
        return body
    lines = body.split("\n")
    start = rnd.randrange(len(lines))
    head = next((lines[i] for i in range(start, -1, -1) if lines[i].startswith("#")), "")
    out, size = ([head] if head and not lines[start].startswith("#") else []), len(head)
    i = start
    while i < len(lines) and size + len(lines[i]) + 1 <= chars:
        out.append(lines[i]); size += len(lines[i]) + 1; i += 1
    if i >= len(lines) and size < chars * 0.6:        # near the end: wrap to the start so the slice is never tiny
        j = 0
        while j < start and size + len(lines[j]) + 1 <= chars:
            out.append(lines[j]); size += len(lines[j]) + 1; j += 1
    return "\n".join(out)


def snap_quote(q: dict, body: str, floor: float = 0.82) -> None:
    """A small model often paraphrases its evidence by a word or two. If the quote is not verbatim but is very close to
    one line of the fiche, replace it with that line (bullet and page mark removed). Otherwise leave it: validate() rejects."""
    ev = q.get("evidence")
    if not isinstance(ev, dict) or not isinstance(ev.get("quote"), str) or norm(ev["quote"]) in norm(body):
        return
    import difflib
    want, best, line = norm(ev["quote"]), 0.0, None
    for l in body.split("\n"):
        text = re.sub(r"\s*\(p\.\d+(?:[-–]\d+)?\)\s*[.;]?\s*$", "", re.sub(r"^\s*[-*•]\s*", "", l)).strip()
        if len(text) < 20 or text.startswith("#"):
            continue
        r = difflib.SequenceMatcher(None, want, norm(text), autojunk=False).ratio()
        if r > best:
            best, line = r, text
    if line and best >= floor:
        ev["quote"] = line[:300]


class Generator:
    judge = None            # judge(topic, questions, rejected) -> the questions a separate call accepted; None serves them all
    dedup_evidence = False
    speculative_refill = True

    def batch_size(self, n):
        return max(n, GEN_BATCH)

    def __init__(self, url, model, ctx=None):
        self.url, self.model = url.rstrip("/"), model
        self.ctx = int(ctx or os.environ.get("QUIZ_CTX", "4096"))          # the router's context for this model
        # Grammar-constrained decoding at every context size. QUIZ_FREEFORM=1 selects the free-form prompt (the one that can draw
        # figures), for a model strong enough to follow it: lfm3 is not (9 of 20 valid questions against 16 of 20).
        small = self.constrained = os.environ.get("QUIZ_FREEFORM") != "1"
        large = self.ctx >= 32768
        self.max_out = 4000 if large or not small else 2000
        self.max_n = GEN_BATCH if not small else 8 if large else 4
        # With a large context the model gets the WHOLE fiche (they are under 10k tokens by construction).
        self.chars = 10 ** 9 if self.ctx >= 32768 or not small else int(max(2500, (self.ctx - 3000) * 2.8))
        self.slots = threading.Semaphore(int(os.environ.get("QUIZ_CONCURRENCY", "2")))   # the router runs lfm3 two at a time
        self.verdict_slot = threading.Semaphore(2)    # short call: never queued behind long question generation

    def call(self, messages, plain=False, schema=None, temp=None):
        req_body = {"model": self.model, "messages": messages, "temperature": temp if temp is not None else 0.4 if plain else (0.3 if self.constrained else 0.6),
                    "max_tokens": 500 if plain else self.max_out}
        if schema:
            req_body["response_format"] = {"type": "json_schema", "json_schema": {"name": "questions", "strict": True, "schema": schema}}
        elif not plain:
            req_body["response_format"] = {"type": "json_object"}
        body = json.dumps(req_body).encode()
        req = urllib.request.Request(self.url + "/v1/chat/completions", body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=GEN_TIMEOUT) as r:
                return json.load(r)["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            print(f"AI router answered {e.code}: {e.read()[:200]!r}", file=sys.stderr, flush=True)
            raise Upstream(MSG_MODEL_DOWN)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"AI router unreachable: {e}", file=sys.stderr, flush=True)
            raise Upstream(MSG_MODEL_DOWN)

    def call_stream(self, messages, schema=None, temp=None):
        """The same request as call(), yielding the reply text as the model writes it."""
        req_body = {"model": self.model, "messages": messages, "max_tokens": self.max_out, "stream": True,
                    "temperature": temp if temp is not None else (0.3 if self.constrained else 0.6),
                    "response_format": {"type": "json_schema", "json_schema": {"name": "questions", "strict": True, "schema": schema}}
                    if schema else {"type": "json_object"}}
        req = urllib.request.Request(self.url + "/v1/chat/completions", json.dumps(req_body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=GEN_TIMEOUT) as r:
                for line in r:
                    if not line.startswith(b"data: "):
                        continue
                    data = line[6:].strip()
                    if data == b"[DONE]":
                        return
                    choices = json.loads(data).get("choices") or []
                    piece = choices[0].get("delta", {}).get("content") if choices else None
                    if piece:
                        yield piece
        except urllib.error.HTTPError as e:
            print(f"AI router answered {e.code}: {e.read()[:200]!r}", file=sys.stderr, flush=True)
            raise Upstream(MSG_MODEL_DOWN)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            print(f"AI router stream failed: {e}", file=sys.stderr, flush=True)
            raise Upstream(MSG_MODEL_DOWN)

    @staticmethod
    def mix(n):
        kinds = TYPES.get(n) or [("single", "single", "multiple", "input")[i % 4] for i in range(n)]
        return ", ".join(f"{kinds.count(k)} {k}" for k in ("single", "multiple", "input") if k in kinds)

    def bilan_line(self, right, total, facts):
        """One sentence of advice from the small local model (Baguettotron on tnp), by few-shot completion: it is a 321M-parameter
        model that copies an instruction back instead of following it, but continues a pattern. `facts`: [(label, fiche, pages)]
        of the questions missed. Raises Upstream when the model is unreachable; the caller checks what comes back."""
        if not self.verdict_slot.acquire(timeout=2):
            raise Busy(MSG_BUSY)
        try:
            body = json.dumps({"model": self.model, "prompt": bilan_prompt(right, total, facts), "temperature": 0,
                               "max_tokens": 90, "stop": ["\n"]}).encode()
            req = urllib.request.Request(self.url + "/v1/completions", body, {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=BILAN_TIMEOUT) as r:
                    return " ".join(str(json.load(r)["choices"][0]["text"]).split())
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, IndexError) as e:
                print(f"bilan model unreachable: {type(e).__name__}", file=sys.stderr, flush=True)
                raise Upstream(MSG_MODEL_DOWN)
        finally:
            self.verdict_slot.release()

    def questions(self, topic, n, avoid, variant=None, level=DEFAULT_LEVEL):
        return list(self.stream(topic, n, avoid, variant, level))  # tests and the A/B harness

    def stream(self, topic, n, avoid, variant=None, level=DEFAULT_LEVEL, used=()):
        """Valid questions, one at a time, each as soon as the model has closed its object."""
        v = VARIANTS[variant or DEFAULT_VARIANT]
        if used and not variant:
            v = VARIANTS["shots_fact"]      # topping up: start from a line no cached question has used, or it repeats itself
        if not self.slots.acquire(timeout=GEN_TIMEOUT):
            raise Busy(MSG_BUSY)
        pages, schema, n = {}, None, min(n, self.max_n)
        try:
            body = window(topic["body"], self.chars)
            small = self.constrained
            if small:
                pages = candidates(body)
                if used:
                    unused = [(k, x) for k, x in pages.items() if k not in used]
                    if len(unused) >= 3:
                        random.shuffle(unused)
                        pages = dict(unused)
                if len(pages) >= 3:
                    n = min(n, len(pages))          # never more questions than there is evidence for
                schema = schema_small(n, pages, v["fact"], v.get("mode", "line"))
            tpl = v["user"] if small else USER
            msg = [{"role": "system", "content": v["system"] if small else SYSTEM}] + (shot_messages(v, tpl, level) if small else []) + [
                   {"role": "user", "content": tpl.format(title=topic["title"], body=body, n=n, mix=self.mix(n), level=LEVELS[level],
                                                          course=topic.get("source", "").split("/")[0] or topic.get("course", ""),
                                                          concepts=", ".join(topic.get("concepts") or []) or "—",
                                                          avoid="(aucune)")}]   # a list here gets copied back: seen_p rejects repeats instead
            good, rejected, valid, seen_p = 0, [], [], set(norm(x) for x in avoid)
            seen_quote = {norm(x) for x in used} if self.dedup_evidence else set()
            items = json_items(self.call_stream(msg, schema=schema, temp=v["temp"] if small else None), "questions")
            while True:
                try:
                    q = next(items)
                except StopIteration:
                    break
                except Upstream:
                    if not valid:         # questions already written are still judged; the reader sees the error otherwise
                        raise
                    rejected.append("generation stopped early")
                    break
                try:
                    q = expand(q, pages=pages)
                    if isinstance(q, dict):
                        snap_quote(q, topic["body"])
                    out = validate(q, topic)
                    prompt_key = norm(out["prompt"])
                    quote_key = norm(out["evidence"]["quote"])
                    if prompt_key in seen_p or (self.dedup_evidence and quote_key in seen_quote):
                        raise ValueError("duplicate question or primary evidence")
                    seen_p.add(prompt_key)
                    seen_quote.add(quote_key)
                except (ValueError, ET.ParseError, AttributeError, TypeError, KeyError) as e:
                    rejected.append(str(e))
                    continue
                if self.judge is None:
                    good += 1
                    yield out
                else:
                    valid.append(out)
            for out in self.judge(topic, valid, rejected) if valid else ():
                good += 1
                yield out
            print(f"gen {topic['id']}: {good} ok, {len(rejected)} rejected {rejected[:4]}", file=sys.stderr, flush=True)
        finally:
            self.slots.release()


JUDGE_SYSTEM = ("You review French revision-quiz questions for university students (CPES, ENS). You did not write them. "
                "Answer only with a JSON object.")
JUDGE_USER = """Course sheet ("fiche", title: {title}):
<<<
{body}
>>>

Questions generated from this sheet:

{questions}

The student wants to be quizzed on REAL COURSE WORK, what an exam on this course expects them to know: KNOWLEDGE, never
SPECIFIC DATA. Test: could a student who learned this course, possibly from another teacher's notes, answer with no
document open, using only what the question and its "Document" lines show? "Quels sont les trois grands domaines du
vivant ?" passes. "Combien d'espèces sont représentées dans le document B du cours 3 ?" fails, and so does a question
whose idea is general but whose expected answer is a value, label or example only this sheet's source gives.
For EACH question:
1. "kind": what the question tests, exactly one of
   - "notion": a definition, mechanism, property, method or result of the course (e.g. what K means in Verhulst's model,
     when H0 is rejected in an ANOVA, which enzyme cuts double-stranded DNA in CRISPR);
   - "reasoning": applying a notion of the course to a case or a calculation the student must actually reason about;
   - "logistics": the organisation of a course, exam, project or library (points, durations, syllabus, objectives,
     instructions, which library, website or database to use);
   - "citation": who wrote or found something, a paper, a date of publication ("according to X et al., 2016");
   - "exercise": the data, sample names, values or steps of one exercise, TD or TP ("the list of eight sequences",
     "how many ATP for 120 forced turns at 2 Hz");
   - "figure": a value, label or colour read on one figure or slide, or a figure that is not shown;
   - "interface": a software display detail (a colour, a pane, a prompt symbol);
   - "example": a detail of one organism or case shown only as an illustration, not as something to learn.
   - "study": a number, percentage, method or finding of one particular study, paper or data set that the course presents
     as a case ("what percentage of retracted articles did the 45 editors handle"), rather than a general result.
   When in doubt between "notion" and another kind, choose the other kind.
2. "correct": true if the marked answer is right and every other option is really wrong, by the sheet and sound science.
3. "clear": true if it is understandable without the sheet and the question does not give its answer away.
4. "why": a few words when the kind is not notion/reasoning or something is false, else "".
Reply with {{"verdicts":[{{"n":1,"kind":"notion","correct":true,"clear":true,"why":""}}, ...]}}, one entry per question."""
JUDGE_KINDS = {"notion", "reasoning"}


def judge_view(n: int, q: dict) -> str:
    out = [f"[{n}] ({q['type']})"]
    out += [f"Document: {x}" for x in q.get("context", [])]
    out.append("Question: " + q["prompt"])
    if "options" in q:
        out += [f"  {'✓' if i in q['correct'] else '✗'} {o}" for i, o in enumerate(q["options"])]
    else:
        out.append("Accepted answers: " + " | ".join(q["accept"]))
    out.append("Explanation: " + q["explanation"])
    return "\n".join(out)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OpenRouterGenerator(Generator):
    """Use the existing prompt, stream parser and validator with explicitly free API routes."""

    dedup_evidence = True
    speculative_refill = False

    def __init__(self, models, api_key, local):
        if not models or not all(re.fullmatch(r"[a-z0-9._-]+/[a-z0-9._-]+:free", m) or m == "openrouter/free"
                                 for m in models):
            raise ValueError("QUIZ_OPENROUTER_MODELS must contain only explicit free model IDs")
        if not api_key:
            raise ValueError("OpenRouter credential is empty")
        super().__init__("https://openrouter.ai/api", models[0], ctx=128000)
        self.models, self.api_key, self.local = models, api_key, local
        self.opener = urllib.request.build_opener(NoRedirect())

    def batch_size(self, n):
        return n  # no speculative work on a shared free quota

    def judge(self, topic, questions, rejected):
        """A second call, which did not write them, keeps only the questions a teacher would ask on this course: real course
        work, right answer, clear. One call per batch (the free quota is counted in requests). No verdict, no question."""
        listing = "\n\n".join(judge_view(i + 1, q) for i, q in enumerate(questions))
        messages = [{"role": "system", "content": JUDGE_SYSTEM},
                    {"role": "user", "content": JUDGE_USER.format(title=topic["title"], body=topic["body"], questions=listing)}]
        body = {"models": self.models, "messages": messages, "stream": True, "max_tokens": 3000, "temperature": 0,
                "response_format": {"type": "json_object"},
                "provider": {"require_parameters": True, "max_price": {"prompt": 0, "completion": 0, "request": 0}}}
        verdicts = {}
        for reasoning in ({"max_tokens": 1024, "exclude": True}, {"enabled": False}):   # as for generation: then without thinking
            try:
                for v in json_items(self._request_pieces({**body, "reasoning": reasoning}), "verdicts"):
                    n = v.get("n") if isinstance(v, dict) else None
                    n = int(n) if isinstance(n, str) and n.isdigit() else n
                    if type(n) is int and 1 <= n <= len(questions):
                        verdicts[n] = v
            except Upstream:
                pass
            if verdicts:                  # a missing verdict rejects its question; it does not cost another request
                break
        if not verdicts:
            rejected.append("judge unavailable")
            return []
        kept = []
        for i, q in enumerate(questions, 1):
            v = verdicts.get(i) or {}
            if v.get("kind") in JUDGE_KINDS and v.get("correct") is True and v.get("clear") is True:
                kept.append(q)
            else:
                rejected.append(f"judge: {v.get('kind')}: {str(v.get('why') or 'no verdict')[:80]}")
        return kept

    @staticmethod
    def mix(n):
        kinds = ("input", "single", "multiple")
        order = ", ".join(kinds[i % len(kinds)] for i in range(n))
        return f"types dans cet ordre exact : {order}; input est une réponse libre, pas un QCM"

    def bilan_line(self, *args):
        # Student outcomes never go to OpenRouter.
        return self.local.bilan_line(*args)

    def call_stream(self, messages, schema=None, temp=None):
        # Different providers support different JSON Schema dialects. Request a
        # JSON object and leave every content check to the existing validator.
        final = messages[-1] if messages else {}
        instructions = ("\nImportant : respecte l'ordre des types, commence par la réponse libre. "
                        "N'interroge ni sur le programme ni sur ce que le cours dit. "
                        "Aucune figure, aucun tableau et aucun schéma de la source ne sont affichés : "
                        "plutôt que les citer, donne dans l'énoncé ou dans context les données nécessaires. "
                        "Teste des notions différentes. Cite mot pour mot une ligne qui établit la réponse ; "
                        "pour un calcul, formule un cas simple et vérifie le résultat avant de l'écrire.")
        messages = [*messages[:-1], {**final, "content": final["content"] + instructions}] if final.get("role") == "user" else messages
        body = {"models": self.models, "messages": messages, "stream": True, "max_tokens": 5000,
                "temperature": temp if temp is not None else 0.3,
                "response_format": {"type": "json_object"},
                "provider": {"require_parameters": True, "max_price": {"prompt": 0, "completion": 0, "request": 0}}}
        attempts = ({"max_tokens": 1024, "exclude": True}, {"enabled": False})
        for reasoning in attempts:
            started = False
            try:
                for piece in self._request_pieces({**body, "reasoning": reasoning}):
                    started = True
                    yield piece
                if started:
                    return
            except Upstream:
                if started or reasoning == attempts[-1]:
                    raise
        raise Upstream(MSG_BAD_OUTPUT)

    def _request_pieces(self, body):
        req = urllib.request.Request(self.url + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": "Bearer " + self.api_key})
        deadline = time.monotonic() + 50
        try:
            with self.opener.open(req, timeout=30) as r:
                while line := r.readline(65537):
                    if len(line) > 65536 or time.monotonic() > deadline:
                        raise ValueError("overlong OpenRouter response")
                    if not line.startswith(b"data: "):
                        continue
                    data = line[6:].strip()
                    if data == b"[DONE]":
                        return
                    event = json.loads(data)
                    if event.get("error"):
                        raise ValueError("OpenRouter stream error")
                    choices = event.get("choices") or []
                    piece = choices[0].get("delta", {}).get("content") if choices else None
                    if isinstance(piece, str) and piece:
                        yield piece
        except (OSError, ValueError, TypeError, AttributeError) as e:
            code = getattr(e, "code", type(e).__name__)
            print(f"OpenRouter question generation failed: {code}", file=sys.stderr, flush=True)
            raise Upstream(MSG_MODEL_DOWN) from None


def json_items(pieces, key: str):
    """The elements of the array at `key` in a JSON object that is still being written: each one is complete as soon as its
    closing brace has arrived, whatever the outer array is. Raises Upstream if no element ever appears."""
    buf, pos, dec, found = "", None, json.JSONDecoder(), 0
    for piece in pieces:
        buf += piece
        if pos is None:
            m = re.search(r'"%s"\s*:\s*\[' % key, buf)
            if not m:
                continue
            pos = m.end()
        elif "}" not in piece:
            continue
        while True:
            while pos < len(buf) and buf[pos] in " \t\r\n,":
                pos += 1
            if pos >= len(buf) or buf[pos] != "{":
                break
            try:
                item, pos = dec.raw_decode(buf, pos)
            except (ValueError, RecursionError):
                break                       # not closed yet
            found += 1
            yield item
    if not found:
        print(f"model output unusable: {buf[:200]!r}", file=sys.stderr, flush=True)
        raise Upstream(MSG_BAD_OUTPUT)


BILAN_TIMEOUT = 4
BILAN_SHOTS = """Résultat : 2 réponses justes sur 3.
Ratées : transversion (Chimie de l'ADN, p. 18).
Bilan : Revoir transversion (Chimie de l'ADN, p. 18) ; le reste est acquis.

Résultat : 1 réponse juste sur 4.
Ratées : degrés de liberté (Tests du χ², p. 30) ; effectifs théoriques (Tests du χ², p. 31) ; loi exponentielle (Lois continues, p. 40).
Bilan : Revoir en priorité degrés de liberté et effectifs théoriques (Tests du χ², p. 30-31), puis loi exponentielle (Lois continues, p. 40).

Résultat : 3 réponses justes sur 5.
Ratées : opéron lactose (Régulation des gènes, p. 8) ; ARN polymérase (Régulation des gènes, p. 5).
Bilan : Revoir ARN polymérase (Régulation des gènes, p. 5) puis opéron lactose (Régulation des gènes, p. 8).

Résultat : 0 réponse juste sur 2.
Ratées : vecteur lentiviral (Vecteurs viraux, p. 22) ; pseudotypage (Vecteurs viraux, p. 24).
Bilan : Revoir vecteur lentiviral et pseudotypage (Vecteurs viraux, p. 22-24).

Résultat : 4 réponses justes sur 6.
Ratées : fonction apply (Introduction à R, p. 14) ; data frame (Introduction à R, p. 9).
Bilan : Revoir data frame (Introduction à R, p. 9) puis fonction apply (Introduction à R, p. 14).

"""
BILAN_VOCAB = set("revoir revoi priorite prior puis reste acquis fiche notion notions reprendre reprend relire definition "
                  "suite suivante passer".split())


def bilan_facts_line(f):
    label, title, pages = f
    return f"{label} ({title}{', p. ' + ', '.join(map(str, sorted(pages))) if pages else ''})"


def bilan_prompt(right: int, total: int, facts: list) -> str:
    s = "s" if right > 1 else ""
    return BILAN_SHOTS + f"Résultat : {right} réponse{s} juste{s} sur {total}.\nRatées : " + " ; ".join(map(bilan_facts_line, facts)) + ".\nBilan :"


def bilan_ok(text: str, facts: list) -> bool:
    """A sentence from the small model is kept only if it says nothing the missed questions do not say: every digit string is
    a page or a number of the facts, every content word comes from them (or is one of a few words of advice), nothing repeats.
    The numbers and names of a bilan are the student's, not the model's."""
    if not 15 <= len(text) <= 260 or text.count("(") != text.count(")"):
        return False
    given = " ".join(bilan_facts_line(f) for f in facts)
    if not set(re.findall(r"\d+", text)) <= set(re.findall(r"\d+", given)):
        return False
    known = stems(given) | {w[:6] for w in BILAN_VOCAB}
    if not {w[:6] for w in words(text).split() if len(w) >= 5} <= known:
        return False
    toks = words(text).split()
    grams = [tuple(toks[i:i + 3]) for i in range(len(toks) - 2)]
    return len(grams) == len(set(grams)) and any(stems(f[0]) & stems(text) for f in facts)


STOP = set("quel quelle quels quelles sont dans avec pour comment pourquoi lors entre leur leurs cette ces elle elles "
           "peut peuvent quoi quand donne donnent faut quelle resulte resultent designe signifie appelle nomme permet "
           "permettent caracterise definit definition".split())


@functools.lru_cache(maxsize=50000)
def stems(prompt: str) -> frozenset:
    """Content words of a question, cut to 6 letters so that désaminée and désamination meet."""
    return frozenset(w[:6] for w in words(prompt).split() if len(w) >= 4 and w not in STOP)


def answer_of(q: dict) -> set:
    return {norm(x) for x in (q.get("accept") or [q["options"][i] for i in q.get("correct", [])])}


def same_question(a: dict, b: dict) -> bool:
    """Two questions asking the same thing in other words: every content word of the shorter prompt is in the longer
    one, or most are and the expected answer is the same. A distinct term (transition / transversion) keeps them apart."""
    x, y = stems(a["prompt"]), stems(b["prompt"])
    small = min(x, y, key=len)
    if len(small) < 2:
        return False
    return small <= (y if small is x else x) or (len(x & y) / len(small) >= 0.75 and bool(answer_of(a) & answer_of(b)))


def bilan_head(right: int, total: int) -> str:
    return f"{right} bonne{'s' if right > 1 else ''} réponse{'s' if right > 1 else ''} sur {total}."


def plain_bilan(right: int, total: int, reread: dict, detail: dict | None = None) -> str:
    """The bilan without a model: the score, then what to reread, worst fiche first, with how many were missed, the
    notions the missed questions were about, and pages."""
    head = bilan_head(right, total)
    if not reread:
        return head + " Toutes les réponses sont justes."
    detail = detail or {}
    parts = []
    for title in sorted(reread, key=lambda t: -detail.get(t, {}).get("missed", 0)):
        ps, d = sorted(reread[title]), detail.get(title, {})
        bits = []
        if d.get("missed"):
            bits.append(f"{d['missed']} ratée{'s' if d['missed'] > 1 else ''} sur {d['asked']}")
        if ps:
            bits.append("p. " + ", ".join(map(str, ps)))
        if d.get("notions"):
            bits.append("notions : " + ", ".join(d["notions"]))
        parts.append(title + (f" ({' ; '.join(bits)})" if bits else ""))
    return head + " À relire : " + " ; ".join(parts) + "."


def notion_of(topic: dict, q: dict):
    """The fiche concept a question is about: the one sharing the most content words with the question and the line
    that answers it. None when nothing is shared (a bilan names no notion rather than a wrong one)."""
    qs = stems(q["prompt"] + " " + q["evidence"]["quote"])
    best, score, size = None, 0, 0
    for c in topic.get("concepts") or []:
        sc = stems(c)
        n = len(sc & qs)
        if n and (n > score or (n == score and len(sc) < size)):      # most shared words, then the shorter concept
            best, score, size = c, n, len(sc)
    return best


GZIP_MIN = 1024
GZIP_TYPES = ("text/", "application/json", "application/javascript", "image/svg+xml")
_GZ = {}


def squeeze(data: bytes, key=None) -> bytes:
    """gzip, kept by (path, mtime) for static files so a bundle is compressed once, not on every request."""
    if key is not None and key in _GZ:
        return _GZ[key]
    out = gzip.compress(data, 6, mtime=0)
    if key is not None:
        if len(_GZ) > 64:
            _GZ.clear()
        _GZ[key] = out
    return out


MSG_BUSY = "Service temporairement occupé."
MSG_MODEL_DOWN = "Génération temporairement indisponible."
MSG_BAD_OUTPUT = "La génération n’a pas produit de réponse exploitable."
MSG_UNKNOWN_QUESTION = "Question indisponible."
MSG_NO_QUESTION = "Aucune question n’a passé la validation pour ce sujet."


def words(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s).lower())
    return " ".join(re.sub(r"[^\w\s]|_", " ", "".join(c for c in s if not unicodedata.combining(c))).split())


def numbers(s: str) -> set:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", s)}


def text_match(accept, answer) -> bool:
    """Right if the answer is, or contains as whole words, one accepted form."""
    a = f" {words(answer)} "
    return any(f" {words(x)} " in a for x in accept if words(x))


def literal_match(accept, answer):
    normalize = lambda s: " ".join(unicodedata.normalize("NFC", s).casefold().split())
    return any(normalize(x) == normalize(answer) for x in accept)


NON_ANSWER = re.compile(r"(je )?(ne )?(sais|connais|vois|me souviens)( pas| plus)?( rien)?|jsp|nsp|idk|rien|"
                        r"(aucune|pas d|sans|pas la moindre) idee|aucune")


def non_answer(answer: str) -> bool:
    """An answer that says nothing about the question: no letters or digits, or an admission. Never a right one."""
    return not any(c.isalnum() for c in answer) or bool(NON_ANSWER.fullmatch(words(answer)))


class DecisionGrader:
    """Client for tnp's pinned Jev v4 scorer. The two questions and thresholds
    come from the held-out French-answer run in quiz-ab/jev4/held.py."""

    questions = [
        {"q": "La réponse de l'étudiant contient-elle tous les éléments de la réponse attendue ?"},
        {"q": "La réponse de l'étudiant est-elle compatible avec la réponse attendue, sans rien affirmer de faux ?"},
    ]

    def __init__(self, url):
        u = urlsplit(url)
        if (u.scheme != "http" or not u.hostname or not ipaddress.ip_address(u.hostname).is_private
                or u.username is not None or not u.port or u.path not in ("", "/") or u.query or u.fragment):
            raise ValueError("QUIZ_DECIDE_URL must be an internal http://IP:port")
        self.url = url.rstrip("/") + "/v1/decide"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.slots = threading.BoundedSemaphore(2)
        self._warm_at, self._warm_mu = 0.0, threading.Lock()

    def warm(self):
        """Ask for one throwaway decision in the background, at most every 45 s. False when one was sent lately."""
        with self._warm_mu:
            if time.monotonic() - self._warm_at < 45:
                return False
            self._warm_at = time.monotonic()
        threading.Thread(target=self._ping, daemon=True).start()
        return True

    def _ping(self):
        try:
            self.grade("Quelle est la réponse ?", "la réponse", ["la réponse"])
        except Exception as e:                       # a warm-up is never worth a log line of its own
            print(f"warm-up: {type(e).__name__}", file=sys.stderr, flush=True)

    def grade(self, prompt, answer, accept):
        body = {"state": f"Question : {prompt}\nRéponse attendue : {' OU '.join(accept)}\nRéponse de l'étudiant : {answer}",
                "questions": self.questions}
        req = urllib.request.Request(self.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        if not self.slots.acquire(blocking=False):
            raise Busy(MSG_GRADER_DOWN)
        try:
            # tnp unloads Jev when idle to share its GPU. The first request
            # includes a cold weight load; it has exceeded 20 s on the fleet.
            with self.opener.open(req, timeout=55) as r:
                results = json.loads(r.read(16385))["results"]
            full, compatible = (d["probabilities"]["true"] for d in results)
            if not all(type(p) in (float, int) and 0 <= p <= 1 for p in (full, compatible)):
                raise ValueError("invalid decision probability")
            ok = compatible >= 0.62 and full >= 0.94
            return {"ok": ok, "close": compatible >= 0.62 and not ok, "score": None, "method": "sens"}
        except (OSError, ValueError, TypeError, KeyError) as e:
            print(f"decision grader unavailable: {getattr(e, 'code', type(e).__name__)}", file=sys.stderr, flush=True)
            raise Upstream(MSG_GRADER_DOWN) from None
        finally:
            self.slots.release()


MSG_GRADER_DOWN = "Correction automatique indisponible."


class Embedder:
    """Semantic grading of free-text answers through the router's /v1/embeddings (cosine similarity)."""

    def __init__(self, url, model, ok=0.84, close=0.70):
        self.url, self.model, self.ok, self.close = url.rstrip("/"), model, ok, close
        self.cache, self.mu = {}, threading.Lock()

    def vectors(self, texts):
        need = [t for t in dict.fromkeys(texts) if t not in self.cache]
        if need:
            body = json.dumps({"model": self.model, "input": need}).encode()
            req = urllib.request.Request(self.url + "/v1/embeddings", body, {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    data = json.load(r)["data"]
                vecs = [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]
                if len(vecs) != len(need) or not all(isinstance(v, list) and v for v in vecs):
                    raise ValueError("bad embeddings payload")
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as e:
                print(f"embedding router failed: {e}", file=sys.stderr, flush=True)
                raise Upstream(MSG_EMBED_DOWN)
            with self.mu:
                if len(self.cache) > 4000:
                    self.cache.clear()
                for t, v in zip(need, vecs):
                    n = math.sqrt(sum(x * x for x in v)) or 1.0
                    self.cache[t] = [x / n for x in v]
        return [self.cache[t] for t in texts]

    def similarity(self, prompt, answer, accept):
        """Best cosine between the answer and one accepted form (the answer alone: a shared question prefix
        would lift every score and blur right from wrong). An accepted form that contains numbers is only matched by an answer that has the same numbers:
        embeddings blur 0.5 and 5."""
        cand = [x for x in accept if not numbers(x) or numbers(x) <= numbers(answer)]
        if not cand:
            return 0.0
        vs = self.vectors([answer] + cand)
        return max(sum(a * b for a, b in zip(vs[0], v)) for v in vs[1:])


MSG_EMBED_DOWN = "Le modèle de correction ne répond pas ; la correction se fait par comparaison de texte."


class Busy(Exception): ...
class Upstream(Exception): ...
class TooMany(Exception): ...


# ------------------------------------------------------------------ http
class NotFound(Exception): ...


class RateLimit:
    """Token bucket per client: question generation costs GPU time and the site is public."""
    def __init__(self, per_minute=20, burst=8):
        self.rate, self.burst, self.b, self.mu = per_minute / 60.0, burst, {}, threading.Lock()

    def take(self, who, now=None):
        now = time.monotonic() if now is None else now
        with self.mu:
            tokens, t0 = self.b.get(who, (self.burst, now))
            tokens = min(self.burst, tokens + (now - t0) * self.rate)
            ok = tokens >= 1
            self.b[who] = (tokens - 1 if ok else tokens, now)
            if len(self.b) > 5000:                      # forget idle clients
                self.b = {k: v for k, v in self.b.items() if now - v[1] < 600}
            return ok


class Job:
    """One running generation that any number of requests can follow."""
    def __init__(self):
        self.items, self.done, self.error, self.cond = [], False, None, threading.Condition()

    def push(self, q):
        with self.cond:
            self.items.append(q)
            self.cond.notify_all()

    def finish(self):
        with self.cond:
            self.done = True
            self.cond.notify_all()

    def follow(self):
        i = 0
        while True:
            with self.cond:
                if not self.cond.wait_for(lambda: self.done or i < len(self.items), timeout=GEN_TIMEOUT + 30):
                    raise Busy(MSG_BUSY)
                if i >= len(self.items):
                    return
                q = self.items[i]
            i += 1
            yield q


class App:
    def __init__(self, topics: Topics, store: Store, gen: Generator, static: Path | None, limit: RateLimit | None = None,
                 embedder: "Embedder | None" = None, grader: "DecisionGrader | None" = None, model_bilan: bool = True):
        self.topics, self.store, self.gen, self.static, self.embedder = topics, store, gen, static, embedder
        self.grader, self.model_bilan = grader, model_bilan
        self._tree = self._coverage = None             # (key, bytes): rebuilt only when the topics or the cache change
        self._graded, self._graded_mu = {}, threading.Lock()
        self.limit = limit or RateLimit()
        self.jobs, self.mu = {}, threading.Lock()
        self.background = threading.Semaphore(1)     # at most one refill nobody waits for: a reader always finds a slot

    def job(self, t, level, n, waiting=True):
        """The generation running for this topic and level, started if none is."""
        key = f'{t["id"]}:{level}'
        with self.mu:
            job = self.jobs.get(key)
            if job is None:
                if not waiting and not self.background.acquire(blocking=False):
                    return None                     # another refill is running: this one can wait for a later request
                job = self.jobs[key] = Job()
                threading.Thread(target=self.generate, args=(key, job, t, level, n, waiting), daemon=True).start()
        return job

    def generate(self, key, job, t, level, n, waiting):
        """Runs apart from any request: every valid question is cached the moment it exists, even if the reader has left."""
        try:
            for _ in range(2 if waiting else 1):      # a reader gets a second round when the first left the series short
                pool = self.store.pool(t, level)
                known = {q["id"] for q in pool}
                used = {x["quote"] for q in pool for x in [q["evidence"], *q["evidence"].get("more", [])]}
                for q in self.gen.stream(t, self.gen.batch_size(n), [q["prompt"] for q in pool], level=level, used=used):
                    if q["id"] not in known:
                        known.add(q["id"])
                        for kept in self.store.add(t, [q], level):     # not stored (same line as a cached one): not sent
                            job.push(kept)
                if len(job.items) >= n:
                    break
        except (Upstream, Busy) as e:
            job.error = e
            print(f"generation {key} failed: {e}", file=sys.stderr, flush=True)
        except Exception:
            import traceback
            traceback.print_exc()
            job.error = Upstream(MSG_BAD_OUTPUT)
        finally:
            with self.mu:
                self.jobs.pop(key, None)
            if not waiting:
                self.background.release()
            job.finish()

    def tree_json(self):
        counts = self.store.counts()
        self.topics.all()
        key = (self.topics.rev, tuple(sorted(counts.items())))
        hit = self._tree
        if hit and hit[0] == key:
            return hit[1]
        raw = json.dumps(self.tree(counts), ensure_ascii=False).encode()
        self._tree = (key, raw)
        return raw

    def coverage_json(self):
        self.topics.all()
        key = (self.topics.rev, self.store.version())
        hit = self._coverage
        if hit and hit[0] == key:
            return hit[1]
        raw = json.dumps(self.coverage(), ensure_ascii=False).encode()
        self._coverage = (key, raw)
        return raw

    def tree(self, counts=None):
        counts = self.store.counts() if counts is None else counts
        courses = {}
        for t in self.topics.all().values():
            c = courses.setdefault(t["course"], {"id": t["course"], "title": t["source"].split("/")[0], "topics": []})
            c["topics"].append({"id": t["id"], "title": t["title"], "concepts": t["concepts"], "pages": t["pages"],
                                "tokens": t["tokens_est"], "questions": counts.get(t["id"], 0), "doc": t["source"]})
        for c in courses.values():
            c["topics"].sort(key=lambda x: (x["doc"], x["pages"][0]))
        return {"courses": sorted(courses.values(), key=lambda c: c["title"])}

    def coverage(self):
        """Question-to-course coverage. The knowledge lines of a fiche are the lines a question may cite (candidates,
        without figure captions); a line is covered when a cached question cites it as evidence. Reported per fiche,
        per course and overall, with how many fiches have any question and a full series (>= 5)."""
        cached = self.store.cached()
        fiches, courses = [], {}
        for t in sorted(self.topics.all().values(), key=lambda t: t["id"]):
            lines = {norm(l) for l in candidates(t["body"], cap=10 ** 6)} - figure_lines(t["body"])
            qs = [q for sha, q in cached.get(t["id"], []) if sha == t["sha"]]
            cited = {norm(x["quote"]) for q in qs for x in [q["evidence"], *q["evidence"].get("more", [])]}
            covered = sum(1 for l in lines if any(c and (c in l or l in c) for c in cited))
            f = {"id": t["id"], "course": t["course"], "title": t["title"], "questions": len(qs),
                 "lines": len(lines), "covered": covered}
            fiches.append(f)
            c = courses.setdefault(t["course"], {"id": t["course"], "title": t["source"].split("/")[0]})
            for k, v in (("fiches", 1), ("with_questions", bool(qs)), ("full", len(qs) >= 5),
                         ("questions", len(qs)), ("lines", len(lines)), ("covered", covered)):
                c[k] = c.get(k, 0) + int(v)
        total = {k: sum(c[k] for c in courses.values())
                 for k in ("fiches", "with_questions", "full", "questions", "lines", "covered")}
        for c in [*courses.values(), total]:
            c["coverage"] = round(c["covered"] / c["lines"], 3) if c["lines"] else 0.0
        return {"total": total, "courses": sorted(courses.values(), key=lambda c: c["coverage"]), "fiches": fiches}

    def find(self, topic_id, qid):
        t = self.topics.all().get(str(topic_id))
        if not t:
            raise NotFound(MSG_UNKNOWN_TOPIC)
        q = self.store.get(t, qid)
        if not q:
            raise NotFound(MSG_UNKNOWN_QUESTION)
        return t, q

    def grade(self, req):
        """Free-text answer: exact/whole-word match first, then semantic similarity. Returns what the UI needs."""
        if not isinstance(req, dict) or not isinstance(req.get("answer"), str) or not isinstance(req.get("id"), str):
            raise ValueError("bad grade request")
        answer = req["answer"].strip()[:300]
        if not answer:
            raise ValueError("empty answer")
        _, q = self.find(req.get("topic"), req["id"])
        accept = q.get("accept") or []
        if q.get("type") != "input" or not accept:
            raise ValueError("not a free-text question")
        out = {"expected": accept}
        if self.grader:
            # A substring match would accept a sentence that negates the key.
            if literal_match(accept, answer):
                return {**out, "ok": True, "close": False, "score": 1.0, "method": "texte"}
            if non_answer(answer):                       # "je ne sais pas" is wrong: no reason to wake a model for it
                return {**out, "ok": False, "close": False, "score": None, "method": "texte"}
            key = (req["id"], words(answer))
            with self._graded_mu:
                hit = self._graded.get(key)
            if hit is None:                              # the same answer to the same question is not judged twice
                hit = self.grader.grade(q["prompt"], answer, accept)
                with self._graded_mu:
                    if len(self._graded) > 2000:
                        self._graded.clear()
                    self._graded[key] = hit
            return {**out, **hit}
        if text_match(accept, answer):
            return {**out, "ok": True, "close": False, "score": 1.0, "method": "texte"}
        if not self.embedder:
            return {**out, "ok": False, "close": False, "score": None, "method": "texte"}
        try:
            sim = self.embedder.similarity(q["prompt"], answer, accept)
        except Upstream:
            return {**out, "ok": False, "close": False, "score": None, "method": "texte"}
        return {**out, "ok": sim >= self.embedder.ok, "close": self.embedder.close <= sim < self.embedder.ok,
                "score": round(sim, 3), "method": "sens"}

    def warm(self, req=None):
        """A series with free-text questions is starting: wake the grader now, it unloads its model when idle."""
        return {"ok": bool(self.grader and self.grader.warm())}

    def verdict(self, req):
        """A short paragraph on what to study, written from the questions the student missed."""
        if not isinstance(req, dict) or not isinstance(req.get("items"), list):
            raise ValueError("bad verdict request")
        items = [x for x in req["items"][:30] if isinstance(x, dict)]
        if not items:
            raise ValueError("no items")
        facts, topics, right, reread, detail = [], [], 0, {}, {}
        for x in items:
            t, q = self.find(x.get("topic"), x.get("id"))
            if t["title"] not in topics:
                topics.append(t["title"])
            d = detail.setdefault(t["title"], {"asked": 0, "missed": 0, "notions": []})
            d["asked"] += 1
            if x.get("ok") is True:
                right += 1
                continue
            d["missed"] += 1
            n = notion_of(t, q)
            if n and n not in d["notions"] and len(d["notions"]) < 3:
                d["notions"].append(n)
            ev = q["evidence"]
            page = f", p.{ev['page']}" if ev.get("page") is not None else ""
            facts.append((n or ev["quote"][:70], t["title"], [ev["page"]] if ev.get("page") is not None else []))
            pages = reread.setdefault(t["title"], [])
            if ev.get("page") is not None and ev["page"] not in pages:
                pages.append(ev["page"])
        text = plain_bilan(right, len(items), reread, detail)
        if self.model_bilan and reread:
            try:
                line = self.gen.bilan_line(right, len(items), facts[:5])
                if bilan_ok(line, facts[:5]):
                    text = bilan_head(right, len(items)) + " " + line.rstrip(" .") + "."
                else:
                    print(f"bilan: model sentence refused: {line[:120]!r}", file=sys.stderr, flush=True)
            except (Upstream, Busy) as e:
                print(f"bilan written without the model: {e}", file=sys.stderr, flush=True)
        return {"text": text}

    def course_questions(self, req):
        """A series drawn at random from every fiche of a course, from the cache only (nothing is generated for it): one question
        per fiche as long as there are fiches left, notions and angles varied, the notions just missed brought back first.
        Each question carries its fiche id (`topic`) so that grading, the bilan and the saved cards work as for one fiche."""
        cid = str(req.get("course"))
        ts = [t for t in self.topics.all().values() if t["course"] == cid]
        if not ts:
            raise NotFound(MSG_UNKNOWN_COURSE)
        n = max(1, min(int(req.get("n", 5)), MAX_N))
        level = req.get("difficulty") or DEFAULT_LEVEL
        if level not in LEVELS:
            raise ValueError("difficulty")
        seen = {x for x in (req.get("seen") or [])[:4000] if isinstance(x, str)}
        revisit = {x for x in (req.get("revisit") or [])[:20] if isinstance(x, str)}
        title = {t["id"]: t["title"] for t in ts}
        pool = [dict(q, topic=tid, fiche=title[tid]) for tid, q in self.store.pool_many(ts, level)]
        anchors = [q for q in pool if q["id"] in revisit]
        fresh = [q for q in pool if q["id"] not in seen]
        random.shuffle(fresh)
        chosen = pick_series(anchors + fresh[:300], seen, n, revisit)       # 300 candidates are plenty for 8 questions
        if not chosen:
            raise NotFound(MSG_NO_COURSE_QUESTION)
        for q in chosen:
            yield {"question": q}
        yield {"done": True, "pool": len(pool)}

    def questions(self, req):
        if not isinstance(req, dict):
            raise ValueError("body must be an object")
        if req.get("course") and not req.get("topic"):
            return self.course_questions(req)
        t = self.topics.all().get(str(req.get("topic")))
        if not t:
            raise NotFound(MSG_UNKNOWN_TOPIC)
        n = max(1, min(int(req.get("n", 5)), MAX_N))
        level = req.get("difficulty") or DEFAULT_LEVEL
        if level not in LEVELS:
            raise ValueError("difficulty")
        seen = {x for x in (req.get("seen") or [])[:2000] if isinstance(x, str)}
        revisit = {x for x in (req.get("revisit") or [])[:20] if isinstance(x, str)}
        pool = self.store.pool(t, level)
        fresh = pick_series(pool, seen, max(n, 2 * n if self.gen.speculative_refill else n), revisit)
        lines = {line_key(q) for q in fresh}
        # Don't spend free hosted quota on speculative refill when the cache is sufficient.
        needed = 2 * n if self.gen.speculative_refill else n
        job = self.job(t, level, n, waiting=len(fresh) < n) if len(fresh) < needed else None
        return self.lines(t, level, n, fresh[:n], seen, job)

    def lines(self, t, level, n, cached, seen, job):
        """What goes to the browser, one object per line: cached questions at once, then new ones as they are written."""
        sent = {q["id"] for q in cached}
        lines = {line_key(q) for q in cached}
        asked = list(cached)
        for q in cached:
            yield {"question": q}
        if job and len(sent) < n:
            for q in job.follow():
                key = line_key(q)
                if (q["id"] not in seen and q["id"] not in sent and key not in lines
                        and not any(same_question(q, a) for a in asked)):
                    sent.add(q["id"]); lines.add(key); asked.append(q)
                    yield {"question": q}
                    if len(sent) >= n:
                        break
        if not sent:
            raise job.error if job and job.error else Upstream(MSG_NO_QUESTION)
        yield {"done": True, "pool": len(self.store.pool(t, level))}


MSG_UNKNOWN_TOPIC = "Sujet inconnu."
MSG_UNKNOWN_COURSE = "Classe inconnue."
MSG_NO_COURSE_QUESTION = "Aucune question disponible pour cette classe pour le moment : ouvrez un sujet pour en générer."
MSG_BAD_REQUEST = "Requête invalide."
MSG_NOT_FOUND = "Page introuvable."
MSG_TOO_BIG = "Requête trop volumineuse."
MSG_RATE = "Limite de requêtes atteinte. Réessai possible dans un instant."
MSG_INTERNAL = "Erreur interne du serveur."
MAX_BODY = 20_000


def make_handler(app: App, trust_proxy: bool = False):
    class H(BaseHTTPRequestHandler):
        server_version = "quiz"
        timeout = 15                          # a client that stalls is dropped, it does not hold a thread forever

        def log_message(self, fmt, *a):
            print(self.address_string(), fmt % a, file=sys.stderr, flush=True)

        def who(self):
            if trust_proxy and self.headers.get("X-Real-IP"):
                return self.headers["X-Real-IP"].strip()[:64]
            return self.client_address[0]

        def send(self, code, obj=None, raw=None, ctype="application/json", extra=None, etag=False, gzkey=None):
            data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
            extra = dict(extra or {})
            if code == 200 and len(data) >= GZIP_MIN and ctype.startswith(GZIP_TYPES):
                extra["Vary"] = "Accept-Encoding"
                if "gzip" in (self.headers.get("Accept-Encoding") or ""):
                    data = squeeze(data, gzkey)
                    extra["Content-Encoding"] = "gzip"
            if etag and code == 200:
                tag = '"' + hashlib.sha1(data).hexdigest()[:20] + '"'      # of the bytes sent: the gzip and plain forms differ
                extra["ETag"] = tag
                if tag in (self.headers.get("If-None-Match") or ""):
                    self.send_response(304)
                    for k in ("ETag", "Vary", "Cache-Control"):
                        if k in extra:
                            self.send_header(k, extra[k])
                    self.end_headers()
                    return
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype.endswith("json") else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                             "font-src 'self'; connect-src 'self'; object-src 'none'; form-action 'none'; "
                             "frame-ancestors 'none'; base-uri 'none'")
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def stream(self, first, rest):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")           # a proxy in front must not hold the lines back
            self.end_headers()                                    # no length: the closed connection ends the body
            try:
                line = first
                while line is not None:
                    self.wfile.write(json.dumps(line, ensure_ascii=False).encode() + b"\n")
                    self.wfile.flush()
                    try:
                        line = next(rest, None)
                    except (Upstream, Busy, NotFound) as e:        # headers are gone: the error is the last line
                        line, rest = {"error": str(e)}, iter(())
            except OSError:
                pass                                              # the reader left; the generation goes on into the cache

        def api(self, fn):
            try:
                out = fn()
                if hasattr(out, "__next__"):
                    return self.stream(next(out), out)            # an error before the first line keeps its HTTP status
                if isinstance(out, bytes):                        # a body built once per change: revalidated by ETag
                    return self.send(200, raw=out, etag=True, extra={"Cache-Control": "no-cache"})
                self.send(200, out)
            except NotFound as e:
                self.send(404, {"error": str(e)})
            except Busy as e:
                self.send(503, {"error": str(e)}, extra={"Retry-After": "10"})
            except TooMany as e:
                self.send(429, {"error": str(e)}, extra={"Retry-After": "10"})
            except Upstream as e:
                self.send(502, {"error": str(e)})
            except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as e:
                print(f"bad request: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                self.send(400, {"error": MSG_BAD_REQUEST})
            except Exception as e:                # nothing leaks to the browser, everything lands in the log
                import traceback
                traceback.print_exc()
                self.send(500, {"error": MSG_INTERNAL})

        def do_GET(self):
            p = self.path.split("?")[0]
            if p == "/quiz/health":
                return self.api(lambda: {"ok": True, "topics": len(app.topics.all())})
            if p == "/quiz/topics":
                return self.api(app.tree_json)
            if p == "/quiz/coverage":
                return self.api(app.coverage_json)
            if p.startswith("/quiz/topics/"):
                def one():
                    t = app.topics.all().get(p.rsplit("/", 1)[1])
                    if not t:
                        raise NotFound(MSG_UNKNOWN_TOPIC)
                    return {k: t[k] for k in ("id", "title", "source", "pages", "concepts", "body")}
                return self.api(one)
            if p.startswith("/quiz/"):
                return self.send(404, {"error": MSG_NOT_FOUND})
            return self.static(p)

        def do_POST(self):
            route = {"/quiz/questions": app.questions, "/quiz/grade": app.grade, "/quiz/verdict": app.verdict,
                     "/quiz/warm": app.warm}.get(
                self.path.split("?")[0])
            if route is None:
                return self.send(404, {"error": MSG_NOT_FOUND})
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self.send(400, {"error": MSG_BAD_REQUEST})
            if not 0 <= n <= MAX_BODY:
                return self.send(413 if n > MAX_BODY else 400, {"error": MSG_TOO_BIG if n > MAX_BODY else MSG_BAD_REQUEST})
            try:
                req = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, RecursionError):
                return self.send(400, {"error": MSG_BAD_REQUEST})
            if not app.limit.take(self.who()):
                return self.send(429, {"error": MSG_RATE}, extra={"Retry-After": "10"})
            self.api(lambda: route(req))

        def static(self, p):
            root = app.static
            if not root:
                return self.send(404, {"error": MSG_NOT_FOUND})
            try:
                f = (root / p.lstrip("/")).resolve()
            except (ValueError, OSError):
                return self.send(400, {"error": MSG_BAD_REQUEST})
            if root.resolve() not in f.parents and f != root.resolve():
                return self.send(403, {"error": MSG_NOT_FOUND})
            if not f.is_file():
                f = root / "index.html"          # SPA fallback
            if not f.is_file():
                return self.send(404, {"error": MSG_NOT_FOUND})
            types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                     ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".jpeg": "image/jpeg",
                     ".png": "image/png", ".json": "application/json", ".ico": "image/x-icon"}
            cache = "public, max-age=31536000, immutable" if "/assets/" in str(f) else "no-cache"
            self.send(200, raw=f.read_bytes(), ctype=types.get(f.suffix, "application/octet-stream"),
                      extra={"Cache-Control": cache}, etag="/assets/" not in str(f), gzkey=(str(f), f.stat().st_mtime_ns))
    return H


class BoundedServer(ThreadingHTTPServer):
    """Threaded, but never more than MAX_CONN handlers at once: the rest are refused, not queued without bound."""
    daemon_threads = True
    MAX_CONN = 64

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.slots = threading.BoundedSemaphore(self.MAX_CONN)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    topics = Path(os.environ.get("QUIZ_TOPICS", "topics"))
    ai = os.environ.get("QUIZ_AI_URL") or os.environ.get("USI_AI_URL")
    if not ai:
        sys.exit("QUIZ_AI_URL (or USI_AI_URL) is not set: question generation has no backend")
    model = os.environ.get("QUIZ_MODEL")
    if not model:
        sys.exit("QUIZ_MODEL is not set: name the chat model the AI router should use")
    static = Path(os.environ["QUIZ_STATIC"]) if os.environ.get("QUIZ_STATIC") else None
    ts = Topics(topics)
    if not ts.all():
        sys.exit(f"no topic files under {topics}")
    store = Store(os.environ.get("QUIZ_DB", "quiz.sqlite"))
    store.purge_stale(ts.all())
    embed_model = os.environ.get("QUIZ_EMBED_MODEL")
    embedder = (Embedder(os.environ.get("QUIZ_EMBED_URL") or ai, embed_model,
                         ok=float(os.environ.get("QUIZ_EMBED_OK", "0.84")), close=float(os.environ.get("QUIZ_EMBED_CLOSE", "0.70")))
                if embed_model else None)
    local = Generator(ai, model)
    models = os.environ.get("QUIZ_OPENROUTER_MODELS")
    decide = os.environ.get("QUIZ_DECIDE_URL")
    if models is not None:
        creds = os.environ.get("CREDENTIALS_DIRECTORY")
        if not creds:
            sys.exit("QUIZ_OPENROUTER_MODELS requires the openrouter-key systemd credential")
        key = (Path(creds) / "openrouter-key").read_text().strip()
        gen = OpenRouterGenerator([m.strip() for m in models.split(",")], key, local)
    else:
        gen = local
    app = App(ts, store, gen, static, embedder=embedder, grader=DecisionGrader(decide) if decide else None,
              model_bilan=os.environ.get("QUIZ_BILAN_MODEL") == "1")
    port = int(os.environ.get("PORT", "8787"))
    srv = BoundedServer((os.environ.get("HOST", "127.0.0.1"), port),
                        make_handler(app, trust_proxy=os.environ.get("QUIZ_TRUST_PROXY") == "1"))
    print(f"quiz on :{port}, {len(ts.all())} topics, questions via {models or ai}, decision grader {decide or 'off'}",
          file=sys.stderr, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
