"""How often does the bilan model's sentence pass the gate? Simulated sessions on a copy of the served question cache.

    python3.14 e2e/bilan_eval.py <sessions> <copy of quiz.sqlite> [model URL, default the tnp router through a local tunnel]
    (ssh -f -N -L 18091:192.168.1.103:8091 -J root@unsuspicious.org root@192.168.1.103)

Run from the repo root. Prints how many sentences were kept and refused, the latency, and examples of each."""
import sys,json,random,time,collections,io,contextlib
sys.path.insert(0,'./server')
import app as A
from pathlib import Path
ts=A.Topics(Path('./topics'))
st=A.Store(sys.argv[2])
gen=A.Generator(sys.argv[3] if len(sys.argv)>3 else "http://127.0.0.1:18091","baguettotron")
app=A.App(ts,st,gen,None)
cached=st.cached()
tids=[t for t in cached if len(cached[t])>=3]
random.seed(4)
res=collections.Counter(); lat=[]; shown=0; refused=[]
for k in range(int(sys.argv[1])):
    topics=random.sample(tids,random.choice([1,1,2]))
    items=[]
    for t in topics:
        qs=[q for sha,q in cached[t]]
        for q in random.sample(qs,min(len(qs),random.choice([2,3]))):
            items.append({"topic":t,"id":q["id"],"ok":random.random()<0.5})
    err=io.StringIO(); t0=time.time()
    with contextlib.redirect_stderr(err):
        out=app.verdict({"items":items})["text"]
    lat.append(time.time()-t0)
    log=err.getvalue()
    if "refused" in log: res["refused"]+=1; refused.append(log.strip()[:200])
    elif "without the model" in log: res["model unreachable"]+=1
    elif all(i["ok"] for i in items): res["all right (no model)"]+=1
    else:
        res["model sentence kept"]+=1
        if shown<8: shown+=1; print("KEPT:",out)
lat.sort()
print(dict(res),"median s",round(lat[len(lat)//2],2),"p90",round(lat[int(len(lat)*.9)],2),"max",round(lat[-1],2))
for r in refused[:6]: print("REFUSED:",r)
