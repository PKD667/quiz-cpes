#!/usr/bin/env python3
"""ENS course tree -> graph of Markdown files.

Deterministic stages (no model, safe to re-run, incremental on content hash):

  1. inventory  walk SRC, classify every file, hash it
  2. extract    text per page/slide/cell, with an honest quality flag
  3. graph      one node per document, one index per course, wikilinks between

The LLM stage (concept nodes, summaries) is separate and reads graph/ only.

The output directory is refused if it is inside the Obsidian vault ~/learn:
this graph is its own repo data, never merged with the notes vault.

Usage: ens2graph.py SRC OUT [--jobs N]
Needs: pymupdf (pip/nix). Everything else is stdlib.
"""
import argparse, hashlib, json, re, sys, unicodedata, zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

SKIP_DIRS = {"_revision Biodiversité", "__MACOSX", ".git"}   # _revision = derived notes, not source
SKIP_NAMES = {".DS_Store"}
TEXT_EXT = {".tex", ".R", ".Rmd", ".py", ".md", ".txt", ".nix", ".fa", ".sty"}
TABLE_EXT = {".csv", ".tsv"}
SKIPPED_EXT = {".png", ".jpg", ".jpeg", ".aux", ".log", ".toc", ".out", ".bak", ".bak2",
               ".lock", ".ldf", ".json", ".zip", ".ods", ".xlsx"}
MIN_CHARS_PER_PAGE = 40   # below this average a PDF is figure/scan-only: flagged, not hidden


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------- extractors: path -> (list of (label, text), note) ----------

def x_pdf(p: Path):
    import fitz
    with fitz.open(p) as d:
        parts = [(f"p.{i+1}", pg.get_text("text").strip()) for i, pg in enumerate(d)]
    return parts, ""

def x_pptx(p: Path):
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"
    with zipfile.ZipFile(p) as z:
        names = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                       key=lambda n: int(re.findall(r"\d+", n)[0]))
        return [(f"slide {i+1}", "\n".join(t.text or "" for t in ET.fromstring(z.read(n)).iter(ns)).strip())
                for i, n in enumerate(names)], ""

def x_ipynb(p: Path):
    nb = json.loads(p.read_text(encoding="utf-8"))
    out = []
    for i, c in enumerate(nb.get("cells", [])):
        src = "".join(c.get("source", [])).strip()
        if not src:
            continue
        out.append((f"cell {i+1}", src if c["cell_type"] == "markdown" else f"```\n{src}\n```"))
    return out, "outputs dropped"

def x_text(p: Path):
    return [("text", p.read_text(encoding="utf-8", errors="replace").strip())], ""

def x_table(p: Path):
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    return [("head", "\n".join(lines[:15]))], f"table, {len(lines)} lines, first 15 kept"

def classify(p: Path):
    e = p.suffix
    if e == ".pdf": return "pdf", x_pdf
    if e == ".pptx": return "pptx", x_pptx
    if e == ".ipynb": return "ipynb", x_ipynb
    if e in TEXT_EXT: return "text", x_text
    if e in TABLE_EXT: return "table", x_table
    return "skipped", None


def process(args):
    src_root, rel = args
    p = src_root / rel
    kind, fn = classify(p)
    rec = {"rel": rel, "kind": kind, "sha": sha(p), "bytes": p.stat().st_size}
    if fn is None:
        rec["status"] = "skipped"
        rec["note"] = f"{p.suffix or 'no extension'} not extracted"
        return rec
    try:
        parts, note = fn(p)
    except Exception as e:   # a failure is recorded, never turned into "empty"
        rec["status"], rec["note"] = "error", f"{type(e).__name__}: {e}"
        return rec
    chars = sum(len(t) for _, t in parts)
    rec.update(parts=parts, note=note, chars=chars, status="ok")
    if kind in ("pdf", "pptx") and parts and chars / len(parts) < MIN_CHARS_PER_PAGE:
        rec["status"] = "no-text"
        rec["note"] = (note + "; " if note else "") + "scan or figure-only, needs OCR/vision"
    return rec


def walk(src: Path):
    for p in sorted(src.rglob("*")):
        if p.is_file() and p.name not in SKIP_NAMES and not (set(p.relative_to(src).parts) & SKIP_DIRS):
            yield str(p.relative_to(src))


def render(rec, nodes):
    rel = Path(rec["rel"])
    parts = list(rel.parts)
    course = slug(parts[0])
    section = "/".join(slug(x) for x in parts[1:-1])
    name = slug(rel.stem) + "-" + rec["sha"][:6]
    node = "/".join(x for x in (course, section, name) if x)
    nodes[node] = rec
    fm = ["---", f'title: "{rel.stem}"', f'source: "{rec["rel"]}"', f"kind: {rec['kind']}",
          f"sha256: {rec['sha']}", f"status: {rec['status']}",
          f"course: \"[[{course}/index]]\""]
    if rec.get("note"): fm.append(f'note: "{rec["note"]}"')
    fm.append("---")
    body = [f"# {rel.stem}", ""]
    if rec["status"] == "ok" or rec["status"] == "no-text":
        for label, text in rec["parts"]:
            if text:
                body += [f"## {label}", "", text, ""]
    else:
        body.append(f"> not extracted: {rec.get('note','')}")
    return node, "\n".join(fm) + "\n\n" + "\n".join(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    src, out = Path(a.src).expanduser().resolve(), Path(a.out).expanduser().resolve()
    vault = (Path.home() / "learn").resolve()
    if out == vault or vault in out.parents:
        sys.exit(f"refusing: {out} is inside the learn vault ({vault})")
    if not src.is_dir():
        sys.exit(f"source not found: {src}")

    files = list(walk(src))
    with ProcessPoolExecutor(a.jobs) as ex:
        recs = list(ex.map(process, [(src, f) for f in files], chunksize=4))

    # stage 3: write nodes; the tree edges are the course folders
    if out.exists():
        for old in out.rglob("*.md"):
            old.unlink()          # generated tree is rebuilt whole: no orphans
    nodes, by_course = {}, {}
    for rec in recs:
        node, text = render(rec, nodes)
        f = out / (node + ".md")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        by_course.setdefault(node.split("/")[0], []).append((node, rec))

    for course, items in sorted(by_course.items()):
        title = next(Path(r["rel"]).parts[0] for _, r in items)
        lines = ["---", f'title: "{title}"', "kind: course", "---", "", f"# {title}", ""]
        sections = {}
        for node, r in items:
            sections.setdefault("/".join(Path(r["rel"]).parts[1:-1]) or "(root)", []).append((node, r))
        for sec, its in sorted(sections.items()):
            lines += [f"## {sec}", ""]
            for node, r in sorted(its, key=lambda x: x[1]["rel"]):
                flag = "" if r["status"] == "ok" else f" — **{r['status']}**"
                lines.append(f"- [[{node}|{Path(r['rel']).stem}]]{flag}")
            lines.append("")
        (out / course / "index.md").write_text("\n".join(lines), encoding="utf-8")

    top = ["---", "title: ENS CPES graph", "kind: root", "---", "", "# ENS CPES", ""]
    top += [f"- [[{c}/index]] ({len(v)} docs)" for c, v in sorted(by_course.items())]
    (out / "index.md").write_text("\n".join(top) + "\n", encoding="utf-8")

    stat = {}
    for r in recs:
        stat[r["status"]] = stat.get(r["status"], 0) + 1
    (out / "manifest.json").write_text(json.dumps(
        [{k: v for k, v in r.items() if k != "parts"} for r in recs], ensure_ascii=False, indent=1))
    print(json.dumps({"files": len(recs), "by_status": stat, "courses": len(by_course)}))

if __name__ == "__main__":
    main()
