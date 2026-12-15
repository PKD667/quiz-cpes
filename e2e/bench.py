#!/usr/bin/env python3
"""Runtime timings of a quiz server, as a student's browser hits it. Stdlib only.

    python3 e2e/bench.py https://unsuspicious.science [--reps 5] [--topic <id>]

Prints, per request: time to first byte, time to the last, bytes on the wire, whether it was compressed.
Questions are asked from a fiche that has cached questions, so no model is called; grading and the bilan do call
their models and are timed as a student would feel them. Medians and worst of --reps runs, with the machine
and python version so the figures can be rerun."""
import argparse, gzip, http.client, json, platform, statistics, sys, time, urllib.parse


def hit(base, method, path, body=None, gz=True):
    """One request; a 429 (the server's per-client bucket: 8 burst, 20 a minute) is waited out and not timed."""
    while True:
        r = hit_once(base, method, path, body, gz)
        if r["status"] != 429:
            return r
        time.sleep(3)


def hit_once(base, method, path, body=None, gz=True):
    u = urllib.parse.urlparse(base)
    c = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=120)
    h = {"Accept-Encoding": "gzip" if gz else "identity"}
    data = None
    if body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    t0 = time.perf_counter()
    c.request(method, path, data, h)
    r = c.getresponse()
    first = r.read(1); t1 = time.perf_counter()
    rest = r.read(); t2 = time.perf_counter()
    raw = first + rest
    enc = r.getheader("Content-Encoding") or ""
    text = gzip.decompress(raw) if enc == "gzip" else raw
    return dict(status=r.status, ttfb=t1 - t0, total=t2 - t0, wire=len(raw), plain=len(text), enc=enc, body=text)


def stats(name, runs):
    ok = [r for r in runs if r["status"] == 200]
    f = lambda k: statistics.median(r[k] for r in ok) if ok else float("nan")
    worst = max((r["total"] for r in ok), default=float("nan"))
    print(f"{name:34} ttfb {f('ttfb') * 1000:7.0f} ms  total {f('total') * 1000:7.0f} ms (worst {worst * 1000:6.0f})  "
          f"wire {int(f('wire')):>8} B  plain {int(f('plain')):>8} B  enc={ok[0]['enc'] or '-' if ok else '?'}  ok {len(ok)}/{len(runs)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("base"); ap.add_argument("--reps", type=int, default=5); ap.add_argument("--topic", default="")
    a = ap.parse_args(); base, n = a.base.rstrip("/"), a.reps
    print(f"{base}  python {platform.python_version()}  {platform.platform()}  {time.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    home = hit(base, "GET", "/")
    import re
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', home["body"].decode())
    stats("GET / (index.html)", [hit(base, "GET", "/") for _ in range(n)])
    for p in assets:
        stats("GET " + p[:28], [hit(base, "GET", p) for _ in range(n)])
    stats("GET /quiz/topics", [hit(base, "GET", "/quiz/topics") for _ in range(n)])
    stats("GET /quiz/topics (no gzip)", [hit(base, "GET", "/quiz/topics", gz=False) for _ in range(n)])
    stats("GET /quiz/coverage", [hit(base, "GET", "/quiz/coverage") for _ in range(max(2, n // 2))])
    cov = json.loads(hit(base, "GET", "/quiz/coverage")["body"])
    tid = a.topic or max(cov["fiches"], key=lambda f: f["questions"])["id"]
    stats(f"GET /quiz/topics/{tid[:8]}", [hit(base, "GET", f"/quiz/topics/{tid}") for _ in range(n)])
    # questions: time to the first line and to the last, from the cache
    runs, got = [], []
    for _ in range(n):
        r = hit(base, "POST", "/quiz/questions", dict(topic=tid, seen=[], n=5, difficulty="moyen"))
        runs.append(r)
        got = [json.loads(l)["question"] for l in r["body"].decode().splitlines() if l.startswith("{") and '"question"' in l]
    stats(f"POST /quiz/questions n=5 ({len(got)} back)", runs)
    inp = next((q for q in got if q["type"] == "input"), None)
    if inp:
        wrong = [hit(base, "POST", "/quiz/grade", dict(topic=tid, id=inp["id"], answer="je ne sais pas")) for _ in range(max(2, n // 2))]
        stats("POST /quiz/grade (free text)", wrong)
    items = [dict(topic=tid, id=q["id"], ok=i % 2 == 0) for i, q in enumerate(got[:5])]
    if items:
        stats("POST /quiz/verdict (bilan)", [hit(base, "POST", "/quiz/verdict", dict(items=items)) for _ in range(max(2, n // 2))])
        print("   bilan text:", json.loads(hit(base, "POST", "/quiz/verdict", dict(items=items))["body"]).get("text", "")[:400].replace("\n", " "))
