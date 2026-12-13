#!/usr/bin/env python3
"""Probe the quiz over HTTPS and optionally run a full question/grade/summary flow."""
import argparse
import json
import urllib.request


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="https://unsuspicious.science")
    p.add_argument("--topic", help="an approved topic ID; omit to check only TLS and health")
    args = p.parse_args()
    url = args.url.rstrip("/")

    def get(path):
        return urllib.request.urlopen(url + path, timeout=15)

    def post(path, body, timeout=120):
        return urllib.request.urlopen(urllib.request.Request(url + path, json.dumps(body).encode(),
                                                             {"Content-Type": "application/json"}), timeout=timeout)

    with get("/quiz/health") as r:
        health = json.load(r)
    assert health.get("ok") is True and health["topics"] > 0, health
    with get("/") as r:
        assert r.headers.get_content_type() == "text/html" and b'<div id="root">' in r.read(16384)
    print("Public quiz health OK; topics:", health["topics"], flush=True)
    if args.topic:
        seen = []
        for _ in range(2):
            with post("/quiz/questions", {"topic": args.topic, "n": 3, "seen": seen}) as r:
                events = [json.loads(line) for line in r]
            assert events[-1].get("done") is True, "incomplete question stream"
            items = [e["question"] for e in events if "question" in e]
            seen.extend(q["id"] for q in items)
            q = next((q for q in items if q["type"] == "input"), None)
            if q:
                break
        assert q is not None, "no free-text question returned"
        with post("/quiz/grade", {"topic": args.topic, "id": q["id"], "answer": q["accept"][0]}) as r:
            exact = json.load(r)
        with post("/quiz/grade", {"topic": args.topic, "id": q["id"], "answer": "Je ne sais pas du tout."}) as r:
            semantic = json.load(r)
        assert exact["ok"] and exact["method"] == "texte", exact
        assert not semantic["ok"] and not semantic["close"] and semantic["method"] == "sens", semantic
        with post("/quiz/verdict", {"items": [{"topic": args.topic, "id": q["id"], "ok": False}]}) as r:
            summary = json.load(r)
        assert len(summary["text"]) >= 40, "no study summary returned"
        print("NDJSON, Jev grading and local study summary OK", flush=True)


if __name__ == "__main__":
    main()
