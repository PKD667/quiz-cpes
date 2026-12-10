#!/usr/bin/env python3
"""Stage 1b (runs on camarade): per-PDF page text + PNGs of the *visual* pages.

A page is visual when real content lives in a figure, not in text. Slide decks repeat a
template image on every page (the test deck has 102 on each), so images whose xref shows
up on >30% of pages are ignored before measuring anything.

  visual = text < MIN_TEXT chars
        or non-template image area > 6% of the page
        or vector drawings > 40

Output, per document id (sha256[:12] of the file):
  OUT/<id>/meta.json            {rel, sha, pages, visual:[page numbers], reasons:{page:why}}
  OUT/<id>/text/p001.txt        every page
  OUT/<id>/pages/p043.jpg       visual pages only, 100 dpi
Usage: render.py SRC OUT [--jobs N] [--only SUBSTRING]
"""
import argparse, hashlib, json, shutil, sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

MIN_TEXT, IMG_FRAC, MAX_DRAW, DPI = 60, 0.06, 40, 100


def doc_id(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def one(args):
    import fitz
    src, rel, out, sha = args
    p = src / rel
    d = Path(out) / sha[:12]
    rec = {"rel": rel, "sha": sha, "id": sha[:12]}
    try:                                    # same bytes already rendered: nothing to do
        m = json.loads((d / "meta.json").read_text())
        return {**m, "rel": rel, "status": "ok", "cached": True}
    except (OSError, ValueError):
        pass                                # missing or unreadable meta: render again
    try:
        doc = fitz.open(p)
    except Exception as e:
        return {**rec, "status": "error", "note": f"{type(e).__name__}: {e}"}
    with doc:
        n = len(doc)
        seen = Counter()
        for pg in doc:
            # placed images only: get_images() returns the shared resource dict, so on
            # some decks every page "contains" every image and all look like template
            for x in {i.get("xref") for i in pg.get_image_info(xrefs=True)} - {0, None}:
                seen[x] += 1
        template = {x for x, c in seen.items() if n >= 6 and x and c / n > 0.30}
        (d / "text").mkdir(parents=True, exist_ok=True)
        visual, reasons = [], {}
        for i, pg in enumerate(doc, 1):
            text = pg.get_text("text").strip()
            (d / "text" / f"p{i:03d}.txt").write_text(text, encoding="utf-8")
            area = pg.rect.width * pg.rect.height
            img_area = 0.0
            for info in pg.get_image_info(xrefs=True):
                if info.get("xref") in template:
                    continue
                b = fitz.Rect(info["bbox"]) & pg.rect
                img_area += max(b.width, 0) * max(b.height, 0)
            ndraw = len(pg.get_drawings())
            why = []
            if len(text) < MIN_TEXT: why.append(f"text={len(text)}")
            if img_area / area > IMG_FRAC: why.append(f"img={img_area/area:.0%}")
            if ndraw > MAX_DRAW: why.append(f"draw={ndraw}")
            if why:
                (d / "pages").mkdir(exist_ok=True)
                pg.get_pixmap(dpi=DPI).save(d / "pages" / f"p{i:03d}.jpg", jpg_quality=70)
                visual.append(i); reasons[i] = ",".join(why)
    rec.update(status="ok", pages=n, visual=visual, reasons=reasons, template_images=len(template))
    tmp = d / "meta.json.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1)); tmp.replace(d / "meta.json")
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--jobs", type=int, default=8); ap.add_argument("--only", default="")
    a = ap.parse_args()
    src = Path(a.src).resolve()
    rels = [str(p.relative_to(src)) for p in sorted(src.rglob("*.pdf"))
            if a.only in str(p) and "_revision" not in str(p)]
    with ProcessPoolExecutor(a.jobs) as ex:
        shas = list(ex.map(doc_id, [src / r for r in rels]))
        first = {}                          # identical files render once; all paths go to corpus.json
        for r, s in zip(rels, shas):
            first.setdefault(s, r)
        recs = list(ex.map(one, [(src, r, a.out, s) for s, r in first.items()]))
    allrels = {}
    for r, s in zip(rels, shas):
        allrels.setdefault(s[:12], []).append(r)
    bad = [r for r in recs if r["status"] != "ok"]
    vis = sum(len(r.get("visual", [])) for r in recs)
    pages = sum(r.get("pages", 0) for r in recs)
    if not a.only and not bad:
        # corpus.json = what exists NOW; everything derived from anything else is stale
        corpus = allrels
        out = Path(a.out)
        (out / "corpus.json").write_text(json.dumps(corpus, ensure_ascii=False, indent=1))
        for old in out.iterdir():
            if old.is_dir() and old.name not in corpus:
                shutil.rmtree(old)
    print(json.dumps({"pdfs": len(recs), "cached": sum(1 for x in recs if x.get("cached")),
                      "errors": len(bad), "pages": pages, "visual_pages": vis}))
    for r in bad: print("ERROR", r["rel"], r["note"], file=sys.stderr)
    if bad: sys.exit(f"{len(bad)} PDF(s) failed")

if __name__ == "__main__":
    main()
