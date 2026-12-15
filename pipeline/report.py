#!/usr/bin/env python3
"""The coverage report of a course, tied to its real documents: after `notions.py load`.

    python3.14 pipeline/report.py            # writes build/notions/report/<course>.md and prints the summary

For each real document of the course: its pages, the pages that a fiche covers, the fiches, and for every notion of those fiches the
angles on which an accepted question exists (old questions on which two taggers agreed, plus new ones that an independent reviewer
accepted). Fiches made from the draft revision manual are flagged: they rest on an unreviewed AI draft, not on the teacher's course.
The syllabus items come from the audits in build/notions/map/ (made before the 30 new fiches existed): their status is shown as
audited, with the fiches that now address them where the match is by title."""
import collections, json, re
from pathlib import Path

OUT = Path("build/notions")
COURSES = {"s5-bio-sant-commune-1": ("sante-commune", "S5 Bio - Santé commune 1"),
           "math-matiques-tronc-commun-mv-et-se": ("maths-tronc-commun", "Mathématiques tronc commun (MV et SE)"),
           "s5-maths-biostatistiques": ("biostats", "S5 Maths - Biostatistiques")}


def fm(text, k):
    m = re.search(rf"(?m)^{k}: (.*)$", text)
    return m[1].strip('"') if m else ""


def ranges(pages):
    out, p = [], sorted(pages)
    for x in p:
        if out and x == out[-1][1] + 1:
            out[-1][1] = x
        else:
            out.append([x, x])
    return ", ".join(f"{a}" if a == b else f"{a}-{b}" for a, b in out)


def main():
    cells = {tuple(k.split("|", 1)): set(v) for k, v in json.loads((OUT / "cells.json").read_text()).items()}
    (OUT / "report").mkdir(exist_ok=True)
    fiches = {}
    for f in Path("topics").glob("*/*.md"):
        t = f.read_text()
        fiches[f.stem] = dict(course=f.parent.name, source=fm(t, "source"), pages=json.loads(fm(t, "pages") or "[0,0]"),
                              title=fm(t, "title"), manual=bool(fm(t, "origin")))
    summary = []
    for course, (slug, root) in COURSES.items():
        mapj = json.loads((OUT / "map" / f"{slug}.json").read_text())
        lines = [f"# {root}: couverture par notion et par angle", ""]
        mine = {t: v for t, v in fiches.items() if v["course"] == course}
        notions = collections.OrderedDict()
        for t in sorted(mine):
            nf = OUT / "n" / f"{t}.json"
            if nf.exists():
                notions[t] = [x["name"] for x in json.loads(nf.read_text())["notions"]]
        tot = sum(len(v) for v in notions.values())
        solid = sum(1 for t, v in notions.items() for n in v if len(cells.get((t, n[:160]), ())) >= 3)
        ang = collections.Counter(a for t, v in notions.items() for n in v for a in cells.get((t, n[:160]), ()))
        manual_n = sum(len(v) for t, v in notions.items() if mine[t]["manual"])
        lines += [f"- {len(mine)} fiches, {tot} notions, **{solid} notions solides** (au moins 3 angles avec une question acceptée) = {100 * solid // max(1, tot)} %",
                  f"- cases (notion, angle) remplies : {dict(ang)}",
                  f"- dont {manual_n} notions portées par des fiches issues du manuel (brouillon IA non relu)", "", "## Documents réels et pages couvertes par une fiche", ""]
        lines += ["| Document | Rôle | Pages | Couvertes | Non couvertes | Fiches |", "|---|---|---|---|---|---|"]
        for d in mapj["documents"]:
            rel = d["rel"] if d["rel"].startswith(root) else root + "/" + d["rel"]
            cov = set()
            ids = []
            for t, v in mine.items():
                if v["source"] == rel:
                    cov |= set(range(v["pages"][0], v["pages"][1] + 1)); ids.append(t)
            n = d.get("pages_total") or 0
            miss = sorted(set(range(1, n + 1)) - cov) if n else []
            lines.append(f"| {rel.split('/', 1)[1]} | {d['role']} | {n or '-'} | {ranges(cov) or '-'} | {ranges(miss) or ('-' if n else 'non paginé')} | {len(ids)} |")
        manual_rel = [t for t, v in mine.items() if v["manual"]]
        if manual_rel:
            lines += ["", "Fiches issues du manuel de révision (pas des diapositives de l'enseignant) :", ""]
            lines += [f"- `{t}` {mine[t]['title']} (manuel p. {mine[t]['pages'][0]}-{mine[t]['pages'][1]})" for t in sorted(manual_rel)]
        lines += ["", "## Points du programme réel (audit antérieur aux 30 nouvelles fiches)", "", "| Point | Source | Statut audité |", "|---|---|---|"]
        for x in mapj["syllabus"]:
            lines.append(f"| {x['item'][:110]} | {x['source'][:40]} | {x['status']} |")
        lines += ["", "## Notions par fiche", ""]
        for t, names in notions.items():
            lines += [f"### `{t}` {mine[t]['title']}" + (" (manuel)" if mine[t]["manual"] else ""), "", "| Notion | Angles |", "|---|---|"]
            for n in names:
                lines.append(f"| {n[:100]} | {', '.join(sorted(cells.get((t, n[:160]), ()))) or '-'} |")
            lines.append("")
        (OUT / "report" / f"{slug}.md").write_text("\n".join(lines))
        summary.append((root, len(mine), tot, solid, dict(ang)))
    for root, nf, tot, solid, ang in summary:
        print(f"{root}: {nf} fiches, {tot} notions, solid {solid} = {100 * solid // max(1, tot)}%, cells {ang}")


if __name__ == "__main__":
    main()
