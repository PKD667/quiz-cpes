#!/usr/bin/env python3
"""Topic files written by Claude subagents (Haiku) instead of the free-model ladder, over the same file protocol.

  write   batch the documents that have no plan yet             build/write/wNN.json   (instructions: WRITE.md)
  fix     batch rejected fiches (quarantined, or 'revise')      build/write/fNN.json   (instructions: WRITE.md)
  register  format-check what the agents wrote, mark it drafted; then `driver.py queue` and review (REVIEW.md)
  review  print the pending review task ids in batches

A writer never reviews its own fiche: reviewers are separate agents, and `driver.py apply` is the only publisher."""
import argparse, json, re
from pathlib import Path
import driver as D

PRIORITY = ["Biodiversité 1", "Santé commune", "Biostatistiques", "Biodiversité 2", "Physique du vivant", "machine learning"]
HEADINGS = ("## Définitions", "## Faits, chiffres, dates, formules", "## Schémas")


def rank(rel):
    return next((i for i, k in enumerate(PRIORITY) if k in rel), len(PRIORITY))


def states(build):
    for sf in sorted((build / "topics").glob("*/state.json")):
        yield sf, json.loads(sf.read_text())


def images(d, lo, hi):
    return [str(d / "pages" / f"p{p:03d}.jpg") for p in range(lo, hi + 1) if (d / "pages" / f"p{p:03d}.jpg").exists()]


def emit(build, prefix, batches):
    out = build / "write"; out.mkdir(exist_ok=True)
    start = len(list(out.glob(f"{prefix}*.json")))
    for n, b in enumerate(batches, start):
        D.write(out / f"{prefix}{n:02d}.json", json.dumps(b, ensure_ascii=False, indent=1))
        print(out / f"{prefix}{n:02d}.json", len(b), "items", sum(x["pages"] for x in b), "pages", b[0]["rel"].split("/")[0])


def pack(items, size):
    batch, total = [], 0
    for x in items:
        if batch and total + x["pages"] > size:
            yield batch
            batch, total = [], 0
        batch.append(x); total += x["pages"]
    if batch:
        yield batch


def cmd_write(a, build):
    taken = {x["id"] for f in (build / "write").glob("w*.json") for x in json.loads(f.read_text())}
    todo = [(d, m) for d, m in D.docs(build, a.only) if not (d / "plan.json").exists() and m["id"] not in taken]
    todo.sort(key=lambda dm: (rank(dm[1]["rel"]), dm[1]["rel"]))
    items = [dict(id=m["id"], rel=m["rel"], pages=m["pages"], text_dir=str(d / "text"), images=images(d, 1, m["pages"]),
                  plan_file=str(d / "plan.json"), topics_dir=str(build / "topics")) for d, m in todo if m.get("pages")]
    emit(build, "w", list(pack(items, a.pages)))


def cmd_fix(a, build):
    items = []
    for sf, st in states(build):
        vf = build / "review" / f"{st['id']}.verdict.json"
        if not vf.exists() or (a.only and not re.search(a.only, st["rel"])):
            continue
        v = D.load_verdict(vf)
        rejected = st["status"] == "drafted" and v["verdict"] == "revise" and st["model"] == "haiku" and st["revisions"] < D.MAX_REVISIONS
        if not (st["status"] == "quarantined" or rejected):
            continue
        d, td = build / st["doc"], sf.parent
        items.append(dict(id=st["id"], rel=st["rel"], pages=st["last"] - st["first"] + 1, draft=str(td / "draft.md"),
                          source=str(td / "source.md"), images=images(d, st["first"], st["last"]),
                          issues=v.get("issues") or [v.get("reason")]))
        vf.rename(td / f"verdict.rev{st['revisions']}.json")
        st.update(status="fixing", model="haiku", revisions=1 if st["status"] == "quarantined" else st["revisions"] + 1)
        D.write(sf, json.dumps(st, ensure_ascii=False, indent=1))
    items.sort(key=lambda x: (rank(x["rel"]), x["rel"]))
    emit(build, "f", list(pack(items, a.pages)))


def problem(md):
    if not md.lstrip().startswith("## À retenir"):
        return "must start with '## À retenir'"
    if D.est_tokens(md) > D.MAX_TOKENS:
        return "too long"
    missing = [h for h in HEADINGS if h not in md]
    return f"missing {missing[0]}" if missing else None


def finish(build, st, td):
    """Format-check a written fiche and hand it to review."""
    draft = td / "draft.md"
    if not draft.exists():
        return "no draft.md"
    md = D.scrub(draft.read_text()).strip() + "\n"
    if err := problem(md):
        return err
    D.write(draft, md)
    st.update(status="drafted", tokens_est=D.est_tokens(md))
    D.write(td / "state.json", json.dumps(st, ensure_ascii=False, indent=1))


def cmd_register(a, build):
    n = 0
    for sf, st in list(states(build)):
        if st["status"] == "fixing":
            if err := finish(build, st, sf.parent):
                D.fail(f"fix {st['id']}", err)
            else:
                n += 1
    for d, meta in D.docs(build, a.only):
        pf = d / "plan.json"
        if not pf.exists():
            continue
        plan = json.loads(pf.read_text())
        if plan.get("model") != "haiku":
            continue
        pos = 1
        for i, t in enumerate(plan["topics"], 1):
            tid = D.topic_id(meta, i); td = build / "topics" / tid
            if t["first"] != pos or t["last"] < t["first"] or D.english(t["title"]):
                D.fail(f"plan {meta['rel']}", f"range or title wrong at {t}"); break
            pos = t["last"] + 1
            if (td / "state.json").exists():
                continue
            td.mkdir(parents=True, exist_ok=True)
            D.write(td / "source.md", D.merged(d, meta, t["first"], t["last"]))
            st = dict(id=tid, doc=meta["id"], rel=meta["rel"], title=t["title"], first=t["first"], last=t["last"],
                      concepts=t.get("concepts", []), model="haiku", tokens_est=0, status="drafted", revisions=0,
                      prompt_version=D.PROMPT_VERSION)
            if err := finish(build, st, td):
                D.fail(f"draft {tid}", err)
            else:
                n += 1
        else:
            if pos != meta["pages"] + 1:
                D.fail(f"plan {meta['rel']}", f"covers to page {pos - 1} of {meta['pages']}")
    print("registered", n)


def cmd_review(a, build):
    ids = [st["id"] for _, st in states(build) if st["status"] == "drafted" and not (build / "review" / f"{st['id']}.verdict.json").exists()]
    for i in range(0, len(ids), a.size):
        print(" ".join(ids[i:i + a.size]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["write", "fix", "register", "review"])
    ap.add_argument("--build", default="build"); ap.add_argument("--only", default="")
    ap.add_argument("--pages", type=int, default=65); ap.add_argument("--size", type=int, default=6)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a, Path(a.build))
    if D.FAILS:
        raise SystemExit(f"{len(D.FAILS)} failure(s), see FAIL lines above")
