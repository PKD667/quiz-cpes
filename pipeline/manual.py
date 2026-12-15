#!/usr/bin/env python3
"""Fiches for the Santé commune 1 CMs that have no slides in the ENS folder (Virologie, Cancérologie, Vaccins, Bactériologie),
written from the draft revision manual, and published through the same review gate as every other fiche.

  prepare   one text file per manual page and an empty plan per chapter       build/manual/<chapter>/text/pNNN.txt
  register  format-check what the writers left in build/manual/<chapter>/NN/draft.md, create the review state   build/topics/<id>-NN/
Then `driver.py queue`, independent reviewers (REVIEW.md), `driver.py apply`.

The manual is an unreviewed AI-written draft (not the teacher's course): every fiche made from it says so in its front matter
(`origin`) and in its source name, which is shown to the student."""
import argparse, hashlib, json, re, subprocess, sys
from pathlib import Path
import driver as D
import agent as A

MANUAL = Path.home() / "ENS" / "Santé commune 1 - Manuel de révision.pdf"
REL = "S5 Bio - Santé commune 1/Manuel de révision (brouillon non relu).pdf"
ORIGIN = "manuel de révision, brouillon IA non relu (pas le cours de l'enseignant)"
CHAPTERS = {"virologie": (13, 35), "cancerologie": (65, 86), "vaccins": (107, 124), "bacteriologie": (125, 149)}
BUILD = Path("build")


def doc_id(chapter):
    return hashlib.sha256(f"{REL}|{chapter}".encode()).hexdigest()[:12]


def cmd_prepare(a):
    for ch, (lo, hi) in CHAPTERS.items():
        d = BUILD / "manual" / ch
        (d / "text").mkdir(parents=True, exist_ok=True)
        for p in range(lo, hi + 1):
            t = subprocess.run(["pdftotext", "-f", str(p), "-l", str(p), "-layout", str(MANUAL), "-"], capture_output=True, text=True).stdout
            D.write(d / "text" / f"p{p:03d}.txt", re.sub(r"\n{3,}", "\n\n", t).strip() + "\n")
        print(ch, f"pages {lo}-{hi}", "->", d)


def cmd_register(a):
    n = 0
    for ch, (lo, hi) in CHAPTERS.items():
        d = BUILD / "manual" / ch
        pf = d / "plan.json"
        if not pf.exists():
            continue
        plan = json.loads(pf.read_text())["topics"]
        pos = lo
        for i, t in enumerate(plan, 1):
            if t["first"] != pos or t["last"] < t["first"] or t["last"] > hi:
                D.fail(f"plan {ch}", f"range wrong at {t['title']}: expected to start at {pos}"); break
            pos = t["last"] + 1
            tid = f"{doc_id(ch)}-{i:02d}"; td = BUILD / "topics" / tid
            if (td / "state.json").exists():
                continue
            draft = d / f"{i:02d}" / "draft.md"
            if not draft.exists():
                D.fail(f"draft {tid}", "no draft.md"); continue
            td.mkdir(parents=True, exist_ok=True)
            D.write(td / "draft.md", draft.read_text())
            src = "\n\n".join(f"## p.{p}\n" + (d / "text" / f"p{p:03d}.txt").read_text() for p in range(t["first"], t["last"] + 1))
            D.write(td / "source.md", src)
            st = dict(id=tid, doc=doc_id(ch), rel=REL, title=t["title"], first=t["first"], last=t["last"], concepts=t.get("concepts", []),
                      model="luna", reviewer="luna (autre agent)", origin=ORIGIN, tokens_est=0, status="drafted", revisions=0,
                      prompt_version=D.PROMPT_VERSION)
            if err := A.finish(BUILD, st, td):
                D.fail(f"draft {tid}", err)
            else:
                n += 1
        else:
            if pos != hi + 1:
                D.fail(f"plan {ch}", f"covers to page {pos - 1}, chapter ends at {hi}")
    print("registered", n)


def cmd_fix(a):
    """Rejected fiches of the manual go to a fixer (batch file build/write/manual-<chapter>.json); accepted ones are left for `apply`.
    The verdict is moved next to the draft so that `driver.py apply` never sees a 'revise' on a luna fiche (it would redraft it
    from a plan this route does not have)."""
    for ch in CHAPTERS:
        items = []
        for sf in sorted((BUILD / "topics").glob(f"{doc_id(ch)}-*/state.json")):
            st = json.loads(sf.read_text()); td = sf.parent
            vf = BUILD / "review" / f"{st['id']}.verdict.json"
            if st["status"] != "drafted" or not vf.exists():
                continue
            v = D.load_verdict(vf)
            if v["verdict"] != "revise":
                continue
            if st["revisions"] >= D.MAX_REVISIONS:
                st["status"] = "quarantined"; D.write(sf, json.dumps(st, ensure_ascii=False, indent=1))
                D.fail(f"quarantined {st['id']}", st["title"]); continue
            items.append(dict(id=st["id"], title=st["title"], draft=str(td / "draft.md"), source=str(td / "source.md"),
                              issues=v.get("issues") or [v.get("reason")]))
            vf.rename(td / f"verdict.rev{st['revisions']}.json")
            st.update(status="fixing", revisions=st["revisions"] + 1)
            D.write(sf, json.dumps(st, ensure_ascii=False, indent=1))
        if items:
            out = BUILD / "write" / f"manual-{ch}.json"
            D.write(out, json.dumps(items, ensure_ascii=False, indent=1))
            print(out, len(items), "fiches")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", choices=["prepare", "register", "fix"])
    a = ap.parse_args(); globals()["cmd_" + a.cmd](a)
    if D.FAILS:
        sys.exit(f"{len(D.FAILS)} failure(s)")
