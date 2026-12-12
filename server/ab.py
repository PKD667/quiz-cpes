"""A/B harness for generation prompts. Same topics, same window and shuffle seed for every variant.
   python3 server/ab.py OUT.json [variant,variant,...] [n_topics]
Writes every valid question with its evidence so reviewers can score them blind (see judge notes in ARCHITECTURE.md)."""
import json, os, pathlib, random, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import app as A

out = sys.argv[1]
names = (sys.argv[2] if len(sys.argv) > 2 else ",".join(A.VARIANTS)).split(",")
k = int(sys.argv[3]) if len(sys.argv) > 3 else 12
topics = A.Topics(pathlib.Path(os.environ.get("QUIZ_TOPICS", "topics"))).all()
ids = sorted(topics)[:: max(1, len(topics) // k)][:k]
g = A.Generator(os.environ.get("QUIZ_AI_URL", "http://127.0.0.1:8081"), os.environ.get("QUIZ_MODEL", "lfm3"))
rows, stats = [], {}
for name in names:
    st = stats[name] = dict(asked=0, valid=0, fail=0, secs=0.0)
    for tid in ids:
        random.seed(f"{tid}")
        t0 = time.time()
        try:
            qs = g.questions(topics[tid], 4, [], variant=name)
        except Exception as e:
            qs, st["fail"] = [], st["fail"] + 1
        st["asked"] += 4; st["valid"] += len(qs); st["secs"] += time.time() - t0
        rows += [dict(variant=name, topic=tid, title=topics[tid]["title"], q=q) for q in qs]
    print(name, st, flush=True)
    json.dump(dict(stats=stats, rows=rows), open(out, "w"), ensure_ascii=False, indent=1)
