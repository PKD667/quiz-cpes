"""Backend tests: python3 -m unittest server/test_app.py  (stdlib only, fake AI endpoint)."""
import gzip, json, math, os, sys, tempfile, time, types, zlib, threading, unittest, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import app as A

TOPIC = """---
id: abc123def456-01
title: "Crises et météorites"
course: s5-bio
source: "S5 Bio/Cours/crises.pdf"
pages: [36, 44]
tokens_est: 900
concepts: ["astroblème", "Raup 1992"]
worker: x
reviewed_by: haiku-5.5
---

# Crises et météorites

## Faits
- Un cratère de plus de 100 km provoque des extinctions majeures (p.43).
- La relation taux d'extinction et diamètre vient de Raup, 1992 (p.43).
- L'impact de Chicxulub, au Yucatán, marque la limite Crétacé-Paléogène (p.44).
- Une couche d'iridium mondiale signe l'origine extraterrestre de l'impact (p.44).
- Les impacts majeurs éjectent des poussières qui bloquent la photosynthèse (p.44).
- Le volcanisme des trapps du Deccan est une cause concurrente de la crise (p.44).
- Les cratères anciens sont effacés par l'érosion et la tectonique des plaques (p.43).
- Un astroblème est la cicatrice géologique laissée par un impact sur une planète (p.43).
"""
LINES = ["Un cratère de plus de 100 km provoque des extinctions majeures",
         "L'impact de Chicxulub, au Yucatán, marque la limite Crétacé-Paléogène",
         "Une couche d'iridium mondiale signe l'origine extraterrestre de l'impact",
         "Les impacts majeurs éjectent des poussières qui bloquent la photosynthèse",
         "Le volcanisme des trapps du Deccan est une cause concurrente de la crise",
         "Les cratères anciens sont effacés par l'érosion et la tectonique des plaques",
         "Un astroblème est la cicatrice géologique laissée par un impact sur une planète"]


PROMPTS = ["Au-delà de quel diamètre un cratère cause-t-il des extinctions majeures ?",
           "Quel cratère marque la limite entre Crétacé et Paléogène ?",
           "Quel élément chimique signe l'origine extraterrestre d'un impact ?",
           "Quel processus biologique est bloqué par les poussières d'un impact ?",
           "Quel phénomène volcanique est une cause concurrente de la crise ?",
           "Pourquoi les cratères anciens sont-ils rarement visibles ?",
           "Comment nomme-t-on la cicatrice géologique laissée par un impact ?"]


def on(i):
    """Evidence on the i-th line of the fixture: the cache keeps one question per line."""
    return {"quote": LINES[i % len(LINES)], "page": 43}
SVG = '<svg viewBox="0 0 100 50"><line x1="0" y1="50" x2="100" y2="0" stroke="black"/><text x="5" y="10" font-size="12">y = x</text></svg>'


def good(**kw):
    q = {"type": "single", "prompt": "Quel diamètre de cratère donne des extinctions majeures ?",
         "options": ["moins de 25 km", "60 km", "plus de 100 km"], "correct": [2],
         "explanation": "Au-delà de 100 km, les extinctions sont majeures.",
         "evidence": {"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": 43}}
    q.update(kw)
    return q


def fake_embedding(text, dim=96):
    """Character-trigram hashing: similar spellings -> similar vectors. Stands in for the router's embed model."""
    t = f"  {text.lower()}  "
    v = [0.0] * dim
    for i in range(len(t) - 2):
        v[zlib.crc32(t[i:i + 3].encode()) % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class Fake(BaseHTTPRequestHandler):
    reply = None; calls = 0; embeds = 0; embed_fails = False; last_body = None
    gate = threading.Event()        # clear it to hold model replies back
    hold, release = threading.Event(), threading.Event()   # hold: stop a stream after its first object

    def log_message(self, *a): pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.endswith("/embeddings"):
            Fake.embeds += 1
            if Fake.embed_fails:
                self.send_response(500); self.end_headers(); return
            texts = json.loads(raw)["input"]
            body = json.dumps({"data": [{"index": i, "embedding": fake_embedding(t)} for i, t in enumerate(texts)]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body); return
        Fake.calls += 1
        Fake.last_body = json.loads(raw)
        Fake.gate.wait(20)
        if Fake.reply is None:
            self.send_response(500); self.end_headers(); return
        if self.path.endswith("/v1/completions"):
            body = json.dumps({"choices": [{"text": Fake.reply}]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body); return
        if Fake.last_body.get("stream"):
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            text, cut = Fake.reply, Fake.reply.find("},") + 2 if Fake.hold.is_set() else 0
            for k in range(0, len(text), 7):
                if cut and k >= cut:
                    Fake.release.wait(20); cut = 0          # the first object is out, the rest is still "being written"
                delta = {"choices": [{"delta": {"content": text[k:k + 7]}}]}
                self.wfile.write(b"data: " + json.dumps(delta).encode() + b"\n\n"); self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n"); return
        body = json.dumps({"choices": [{"message": {"content": Fake.reply}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        (d / "t").mkdir(); (d / "t" / "a.md").write_text(TOPIC)
        cls.ai = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.ai.serve_forever, daemon=True).start()
        ts = A.Topics(d / "t")
        cls.topic = ts.all()["abc123def456-01"]
        cls.store = A.Store(str(d / "q.sqlite"))
        cls.app = A.App(ts, cls.store, A.Generator(f"http://127.0.0.1:{cls.ai.server_port}", "m"), None,
                        A.RateLimit(per_minute=100000, burst=100000))
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), A.make_handler(cls.app))
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.http.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.ai.shutdown(); cls.http.shutdown(); cls.tmp.cleanup()

    def post(self, path, obj):
        r = urllib.request.Request(self.base + path, json.dumps(obj).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r) as x:
                if "ndjson" not in x.headers.get("Content-Type", ""):
                    return x.status, json.load(x)
                lines = [json.loads(l) for l in x]
                out = {"questions": [l["question"] for l in lines if "question" in l]}
                for l in lines:
                    out.update({k: v for k, v in l.items() if k in ("done", "pool", "error")})
                return x.status, out
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)


class Sanitizer(unittest.TestCase):
    def test_ids_are_namespaced_and_references_follow(self):
        s = ('<svg viewBox="0 0 100 50"><defs><marker id="a" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">'
             '<path d="M0,0 L6,3 L0,6 z" fill="black"/></marker></defs>'
             '<line x1="5" y1="25" x2="90" y2="25" stroke="black" marker-end="url(#a)"/></svg>')
        out = A.sanitize_svg(s)
        import re as _re
        mid = _re.search(r'<marker[^>]* id="([^"]+)"', out).group(1)
        self.assertNotEqual(mid, "a"); self.assertIn(f"url(#{mid})", out)

    def test_dangling_reference_and_loose_numbers_refused(self):
        for bad in ['<svg viewBox="0 0 9 9"><line x1="0" y1="0" x2="9" y2="9" marker-end="url(#nope)"/></svg>',
                    '<svg viewBox="0 0 9 9"><rect x="abc" y="0" width="1" height="1"/></svg>',
                    '<svg viewBox="0 0 9 9"><line x1="0" y1="0" x2="9" y2="9" stroke-dasharray="1,1,1,1,1,1,1,1,1,1"/></svg>',
                    '<svg viewBox="0 0 9 9"><text font-family="expression(alert(1))">x</text></svg>']:
            with self.subTest(bad[:50]), self.assertRaises(ValueError):
                A.sanitize_svg(bad)

    def test_accepts_plain_figure(self):
        out = A.sanitize_svg(SVG)
        self.assertIn("<line", out); self.assertIn('xmlns="http://www.w3.org/2000/svg"', out)

    def test_refuses_everything_active(self):
        bad = [
            '<svg viewBox="0 0 1 1"><script>alert(1)</script></svg>',
            '<svg viewBox="0 0 1 1" onload="alert(1)"/>',
            '<svg viewBox="0 0 1 1"><a href="javascript:alert(1)"><text>x</text></a></svg>',
            '<svg viewBox="0 0 1 1"><image href="http://evil/x.png"/></svg>',
            '<svg viewBox="0 0 1 1"><rect style="fill:url(http://evil)" width="1" height="1"/></svg>',
            '<svg viewBox="0 0 1 1"><rect fill="url(http://evil/x)" width="1" height="1"/></svg>',
            '<svg viewBox="0 0 1 1"><foreignObject><div/></foreignObject></svg>',
            '<svg><rect width="1" height="1"/></svg>',                       # no viewBox
            '<!DOCTYPE svg [<!ENTITY a "b">]><svg viewBox="0 0 1 1"/>',
            '<div viewBox="0 0 1 1"/>',
            "<svg viewBox=\"0 0 1 1\">" + "<g>" * 12 + "</g>" * 12 + "</svg>",
            "<svg viewBox=\"0 0 1 1\"><text>" + "x" * 9000 + "</text></svg>",
        ]
        for s in bad:
            with self.subTest(s=s[:60]):
                with self.assertRaises((ValueError, A.ET.ParseError)):
                    A.sanitize_svg(s)

    def test_marker_arrow_ok(self):
        s = ('<svg viewBox="0 0 100 50"><defs><marker id="a" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">'
             '<path d="M0,0 L6,3 L0,6 z" fill="black"/></marker></defs>'
             '<line x1="5" y1="25" x2="90" y2="25" stroke="black" marker-end="url(#a)"/></svg>')
        self.assertIn("marker-end", A.sanitize_svg(s))


class Validation(Base):
    def test_good_question_gets_stable_id(self):
        a, b = A.validate(good(), self.topic), A.validate(good(), self.topic)
        self.assertEqual(a["id"], b["id"]); self.assertEqual(a["correct"], [2])

    def test_rejections(self):
        cases = {
            "evidence not verbatim": good(evidence={"quote": "Un cratère de 5 km détruit tout sur Terre", "page": 1}),
            "evidence missing": good(evidence={}),
            "index out of range": good(correct=[7]),
            "single with two answers": good(correct=[0, 1]),
            "duplicate options": good(options=["a b", "a b", "plus de 100 km"]),
            "too few options": good(options=["a", "b"], correct=[0]),
            "no explanation": good(explanation=""),
            "bad type": good(type="essay"),
            "multiple with all correct": good(type="multiple", correct=[0, 1, 2]),
            "bad figure": good(prompt="Sur la figure ci-dessous, quel diamètre donne des extinctions majeures ?", figure='<svg viewBox="0 0 1 1"><script/></svg>'),
        }
        for name, q in cases.items():
            with self.subTest(name), self.assertRaises((ValueError, TypeError, A.ET.ParseError)):
                A.validate(q, self.topic)

    def test_quote_tolerates_escaping_bullets_and_page_markers_but_not_words(self):
        spans = good(evidence={"quote": "Les points d'équilibre sont les solutions de $f(y)=0$ : ici $y^*=0$ et $y^*=K$ (p.2). Un équilibre $y^*$ est stable", "page": 2})
        t = {**self.topic, "body": "- Les points d'équilibre sont les solutions de $f(y)=0$ : ici $y^*=0$ et $y^*=K$ (p.2).\n- Un équilibre $y^*$ est stable si $f'(y^*)<0$ (p.3).\n- Portrait $y\\mapsto f(y)$ parabole"}
        A.validate(spans, t)                                        # crosses a bullet and a page marker
        A.validate(good(evidence={"quote": "Portrait $y\\\\mapsto f(y)$ parabole", "page": 3}), t)   # doubled backslash
        with self.assertRaises(ValueError):                         # one word changed: still refused
            A.validate(good(evidence={"quote": "Les points d'équilibre sont les solutions de $f(y)=1$ : ici", "page": 2}), t)

    def test_figure_without_mention_is_dropped_not_served(self):
        q = A.validate(good(figure=SVG), self.topic)                # prompt does not mention a figure
        self.assertNotIn("figure", q)
        q = A.validate(good(prompt="Sur la figure ci-dessous, quel diamètre donne des extinctions majeures ?", figure=SVG), self.topic)
        self.assertIn("<svg", q["figure"])

    def test_source_visual_must_be_attached(self):
        for prompt in (
            "Quelles sont les trois origines possibles du génome mitochondrial des pommes domestiques selon la figure 1 ?",
            "Selon le tableau ci-dessous, quelle valeur constitue le seuil critique ?",
            "Quelle tendance apparaît sur le graphique ?",
            "Que montre le diagramme n°2 sur la stabilité ?",
        ):
            with self.subTest(prompt), self.assertRaisesRegex(ValueError, "visual that is not attached"):
                A.validate(good(prompt=prompt), self.topic)
        q = A.validate(good(prompt="Selon la figure 1, quel diamètre donne des extinctions majeures ?", figure=SVG), self.topic)
        self.assertIn("<svg", q["figure"])
        self.assertEqual(q["checked"], A.PROMPT_VERSION)

    def test_hostile_llm_output_is_refused(self):
        for name, q in {
            "bool index": good(correct=[True]),
            "empty-after-normalisation quote": good(evidence={"quote": "$$$$$$$$$$$$$$", "page": 1}),
            "page is an object": good(evidence={"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": {"x": 1}}),
            "huge prompt": good(prompt="Quelle est la réponse ? " + "x" * 800),
            "answer quoted in the question": good(prompt="Le cours dit : « plus de 100 km ». Quel diamètre donne des extinctions majeures ?"),
            "too many accepted answers": {"type": "input", "prompt": "Quelle loi donne la relation ?", "accept": ["a"] * 30,
                                          "explanation": "C'est ainsi.", "evidence": good()["evidence"]},
        }.items():
            with self.subTest(name), self.assertRaises((ValueError, TypeError)):
                A.validate(q, self.topic)

    def test_input_and_figure_and_latex_kept(self):
        q = A.validate({"type": "input", "prompt": "Quelle loi donne $E = mc^2$ ? Voir figure.",
                        "accept": ["raup"], "explanation": "C'est Raup.", "figure": SVG,
                        "evidence": {"quote": "vient de Raup, 1992", "page": 43}}, self.topic)
        self.assertIn("$E = mc^2$", q["prompt"]); self.assertIn("<svg", q["figure"])


class Api(Base):
    def setUp(self):
        Fake.calls = 0; Fake.gate.set()
        with self.store.lock:
            self.store.db.execute("DELETE FROM q"); self.store.db.commit()

    def test_tree_and_topic(self):
        with urllib.request.urlopen(self.base + "/quiz/topics") as r:
            tree = json.load(r)
        t = tree["courses"][0]["topics"][0]
        self.assertEqual(t["id"], "abc123def456-01"); self.assertEqual(tree["courses"][0]["title"], "S5 Bio")
        with urllib.request.urlopen(self.base + "/quiz/topics/abc123def456-01") as r:
            self.assertIn("extinctions majeures", json.load(r)["body"])

    def test_generate_cache_and_seen(self):
        qs = [good(prompt=PROMPTS[i % len(PROMPTS)], evidence=on(i)) for i in range(6)]
        Fake.reply = json.dumps({"questions": qs})
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 3})
        self.assertEqual(code, 200); self.assertEqual(len(r["questions"]), 3); self.assertEqual(Fake.calls, 1)
        seen = [q["id"] for q in r["questions"]]
        code, r2 = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 3, "seen": seen})
        self.assertEqual(code, 200)
        self.assertFalse(set(seen) & {q["id"] for q in r2["questions"]})

    def test_cached_questions_are_not_held_up_by_a_running_generation(self):
        import time
        Fake.reply = json.dumps({"questions": [good(prompt=PROMPTS[i % len(PROMPTS)], evidence=on(i)) for i in range(6)]})
        self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 2})      # fills the pool (6)
        Fake.gate.clear()                                                        # model now hangs
        t0 = time.time()
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 5, "seen": []})   # 6 < 2*5: triggers a refill
        self.assertEqual(code, 200); self.assertEqual(len(r["questions"]), 5)
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 5, "seen": []})   # refill still stuck on the gate
        self.assertEqual(code, 200)
        self.assertLess(time.time() - t0, 5, "cached questions must come back while the model is busy")
        Fake.gate.set()

    def test_invalid_questions_are_dropped_not_served(self):
        Fake.reply = json.dumps({"questions": [good(evidence={"quote": "texte inventé par le modèle", "page": 1})] * 3})
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 2})
        self.assertEqual(code, 502); self.assertEqual(r["error"], A.MSG_NO_QUESTION)

    def test_model_down_is_loud(self):
        Fake.reply = None
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 2})
        self.assertEqual(code, 502); self.assertEqual(r["error"], A.MSG_MODEL_DOWN)
        self.assertNotIn("127.0.0.1", r["error"], "router details must not reach the browser")

    def test_garbage_model_output(self):
        Fake.reply = "Désolé, je ne peux pas."
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01"})
        self.assertEqual(code, 502)

    def test_hostile_requests(self):
        import http.client
        host, port = self.base[7:].split(":")
        for hdr, want in [("-5", 400), ("abc", 400), ("99999999", 413)]:
            c = http.client.HTTPConnection(host, int(port), timeout=5)
            c.putrequest("POST", "/quiz/questions"); c.putheader("Content-Length", hdr); c.endheaders()
            self.assertEqual(c.getresponse().status, want, hdr); c.close()
        c = http.client.HTTPConnection(host, int(port), timeout=5)
        c.request("POST", "/quiz/questions", body=b"[" * 15000, headers={"Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 400); c.close()
        self.assertEqual(self.post("/quiz/questions", ["not", "an", "object"])[0], 400)
        self.assertEqual(self.post("/quiz/questions", {"topic": "abc123def456-01", "n": float("inf")})[0], 400)

    def test_internal_errors_do_not_leak_and_do_not_drop_the_connection(self):
        real = self.app.questions
        self.app.questions = lambda req: (_ for _ in ()).throw(RuntimeError("secret path /root/x"))
        try:
            code, r = self.post("/quiz/questions", {"topic": "abc123def456-01"})
        finally:
            self.app.questions = real
        self.assertEqual(code, 500); self.assertNotIn("secret", r["error"]); self.assertIn("Erreur interne", r["error"])

    def test_only_one_refill_runs_per_topic(self):
        import time
        lines = ["Un cratère de plus de 100 km provoque des extinctions majeures",
                 "La relation taux d'extinction et diamètre vient de Raup, 1992"]   # one question per line: the pool holds 2
        Fake.reply = json.dumps({"questions": [good(prompt=PROMPTS[i % len(PROMPTS)],
                                                    evidence={"quote": lines[i % 2], "page": 43}) for i in range(6)]})
        self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 2})          # fills the pool, 1 model call
        Fake.gate.clear()
        for _ in range(6):
            self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 2})      # served from the pool; each would start a refill
        Fake.gate.set(); time.sleep(1.0)
        self.assertLessEqual(Fake.calls, 4, f"expected 1 fill + at most 1 refill, of up to 2 rounds each, saw {Fake.calls}")

    def test_bad_requests(self):
        self.assertEqual(self.post("/quiz/questions", {"topic": "nope"})[0], 404)
        self.assertEqual(self.post("/quiz/questions", {"topic": "abc123def456-01", "n": "x"})[0], 400)
        self.assertEqual(self.post("/quiz/nothing", {})[0], 404)

    def test_stale_questions_purged_when_topic_changes(self):
        Fake.reply = json.dumps({"questions": [good()]})
        self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 1})
        self.assertEqual(self.store.counts().get("abc123def456-01"), 1)
        changed = {"abc123def456-01": {**self.topic, "sha": "different"}}
        self.store.purge_stale(changed)
        self.assertEqual(self.store.counts().get("abc123def456-01", 0), 0)


class Window(unittest.TestCase):
    BODY = "\n".join(["## Partie A"] + [f"- fait numéro {i} sur les cratères (p.{i})" for i in range(300)])

    def test_slice_fits_budget_and_keeps_its_heading(self):
        import random
        for seed in range(30):
            w = A.window(self.BODY, 800, random.Random(seed))
            self.assertLessEqual(len(w), 800 + 40)
            self.assertGreater(len(w), 300, "never a tiny slice, even near the end")
            self.assertTrue(set(w.split("\n")) <= set(self.BODY.split("\n")), "only whole lines of the fiche")
        self.assertEqual(A.window("court", 800), "court")

    def test_small_context_clamps_generation(self):
        g = A.Generator("http://x", "m", ctx=4096)
        self.assertEqual((g.max_n, g.max_out), (4, 2000)); self.assertLess(g.chars, 5000)
        mid = A.Generator("http://x", "m", ctx=16384)
        self.assertGreater(mid.chars, 12000); self.assertEqual(mid.max_n, 4)
        full = A.Generator("http://x", "m", ctx=128000)
        self.assertTrue(full.constrained, "a large context keeps constrained decoding")
        self.assertEqual(full.max_n, 8); self.assertGreater(full.chars, 10 ** 6, "the whole fiche")
        with mock.patch.dict(os.environ, {"QUIZ_FREEFORM": "1"}):
            free = A.Generator("http://x", "m", ctx=128000)
        self.assertEqual(free.max_n, A.GEN_BATCH); self.assertGreater(free.chars, 10 ** 6)


class SnapQuote(unittest.TestCase):
    BODY = "## Faits\n- Un cratère de plus de 100 km provoque des extinctions majeures (p.43).\n- La relation vient de Raup, 1992 (p.43)."

    def test_close_paraphrase_is_snapped_to_the_real_line(self):
        q = {"evidence": {"quote": "Un cratère de plus de 100 km provoque des extinctions importantes"}}
        A.snap_quote(q, self.BODY)
        self.assertEqual(q["evidence"]["quote"], "Un cratère de plus de 100 km provoque des extinctions majeures")

    def test_verbatim_and_unrelated_quotes_are_left_alone(self):
        ok = {"evidence": {"quote": "La relation vient de Raup, 1992"}}; A.snap_quote(ok, self.BODY)
        self.assertEqual(ok["evidence"]["quote"], "La relation vient de Raup, 1992")
        far = {"evidence": {"quote": "La mitose comporte quatre phases successives bien distinctes"}}; A.snap_quote(far, self.BODY)
        self.assertTrue(far["evidence"]["quote"].startswith("La mitose"), "not close to anything: validate() will reject it")


class SmallModelFormat(unittest.TestCase):
    def test_expand_builds_options_and_indices(self):
        import random
        q = A.expand({"type": "single", "quote": "Q", "page": 3, "question": "Quel est X ?", "answer": "A", "wrong": ["B", "C", "D"], "why": "Parce que."},
                     random.Random(1))
        self.assertEqual(sorted(q["options"]), ["A", "B", "C", "D"]); self.assertEqual(q["options"][q["correct"][0]], "A")
        m = A.expand({"type": "multiple", "quote": "Q", "question": "Quels ?", "answers": ["A", "B"], "wrong": ["C", "D"], "why": "w"}, random.Random(2))
        self.assertEqual(sorted(m["options"][i] for i in m["correct"]), ["A", "B"])
        i = A.expand({"type": "input", "quote": "Q", "question": "Combien ?", "answer": "Quatre", "why": "w"})
        self.assertEqual(i["accept"], ["Quatre"])           # case kept for display; matching ignores it
        self.assertTrue(A.text_match(i["accept"], "quatre") and A.literal_match(i["accept"], "QUATRE"))
        self.assertEqual(A.expand({"prompt": "déjà canonique"}), {"prompt": "déjà canonique"})

    def test_questions_that_need_the_fiche_or_use_placeholders_are_rejected(self):
        t = {"sha": "x", "body": "Un cratère de plus de 100 km provoque des extinctions majeures (p.43)."}
        base = dict(type="single", options=["a b", "c d", "e f"], correct=[0], explanation="Parce que.",
                    evidence={"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": 43})
        for bad in [dict(prompt="Quel est le fait à retenir de cette section ?"), dict(prompt="Que dit la fiche à propos du cratère ?"),
                    dict(prompt="Quel diamètre provoque des extinctions ?", options=["Réponse 1", "Réponse 2", "c d"])]:
            with self.subTest(bad["prompt"]), self.assertRaises(ValueError):
                A.validate({**base, **bad}, t)
        A.validate({**base, "prompt": "Quel diamètre provoque des extinctions majeures ?"}, t)


class ConstrainedDecoding(unittest.TestCase):
    WIN = ("## Faits\n- Un cratère de plus de 100 km provoque des extinctions majeures (p.43).\n"
           "- La relation entre taux d'extinction et diamètre vient de Raup (p.44-45).\n- $x^2+y^2$ (p.2)\n"
           "- Le cours ne signale pas de piège particulier.\n- court\n- Les impacts de météorites sont une cause possible de crise (p.46).")

    def test_candidates_are_clean_real_lines_with_their_page(self):
        c = A.candidates(self.WIN)
        self.assertEqual(c["Un cratère de plus de 100 km provoque des extinctions majeures"], 43)
        self.assertEqual(c["La relation entre taux d'extinction et diamètre vient de Raup"], 44)
        self.assertEqual(len(c), 3, "formula-only, too short and note lines are not offered")
        for q in c:
            self.assertIn(A.norm(q), A.norm(self.WIN), "verbatim by construction")

    def test_schema_forces_the_shape(self):
        quotes = [f"Une phrase numéro {k} qui parle des cratères et des extinctions" for k in range(9)]
        sch = A.schema_small(4, quotes)
        arr = sch["properties"]["questions"]
        self.assertEqual((arr["minItems"], arr["maxItems"]), (4, 4))
        kinds = [x["properties"]["type"]["const"] for x in arr["prefixItems"]]
        self.assertEqual(kinds, ["single", "single", "multiple", "input"])
        single, _, multiple, inp = arr["prefixItems"]
        self.assertEqual(single["properties"]["wrong"]["minItems"], 3); self.assertEqual(multiple["properties"]["wrong"]["maxItems"], 2)
        self.assertIn("answer", inp["required"]); self.assertNotIn("wrong", inp["properties"])
        self.assertTrue(all(x["additionalProperties"] is False for x in arr["prefixItems"]))
        groups = [x["properties"]["quote"]["enum"] for x in arr["prefixItems"]]
        flat = [q for g in groups for q in g]
        self.assertEqual(len(flat), len(set(flat)), "no two questions can quote the same line")
        self.assertTrue(set(flat) <= set(quotes))

    def test_single_backslash_latex_survives_json_decoding(self):
        raw = '{"a": "$\\frac{1}{n}$"}'.replace("\\\\", "\\")
        broken = json.loads('{"a": "$\\frac{1}{n}\\bar{X}$"}'.replace("\\\\", "\\"))["a"]
        self.assertIn("\x0c", broken)
        self.assertEqual(A.unctrl(broken), "$\\frac{1}{n}\\bar{X}$")

    def test_foreign_script_is_rejected(self):
        t = {"sha": "x", "body": "Un cratère de plus de 100 km provoque des extinctions majeures (p.43)."}
        q = dict(type="input", prompt="Quel diamètre provoque des extinctions majeures ?", accept=["100 km 漿"], explanation="Parce que.",
                 evidence={"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": 43})
        with self.assertRaises(ValueError):
            A.validate(q, t)


class Arguments(unittest.TestCase):
    TOPIC = {"id": "x", "title": "Cratères", "course": "geo", "source": "S1 - Géo/a.pdf", "concepts": ["cratère"], "sha": "x",
             "body": "## Faits\n- Un cratère de plus de 100 km provoque des extinctions majeures (p.43).\n- La relation vient de Raup, publiée en 1992 (p.43).\n- Les impacts de météorites sont une cause possible de crise (p.46)."}

    def fake(self, variant):
        g, calls = A.Generator("http://x", "m", ctx=128000), []

        def call(messages, plain=False, schema=None, temp=None):
            calls.append((list(messages), schema))
            return json.dumps({"questions": []})
        g.call = call

        def call_stream(messages, schema=None, temp=None):
            calls.append((list(messages), schema))
            yield '{"questions": [{}]}'
        g.call_stream = call_stream
        g.questions(self.TOPIC, 8, ["Déjà posée ?"], variant=variant, level="difficile")
        return calls

    def test_prompt_carries_the_whole_fiche_and_the_arguments(self):
        (messages, schema), = self.fake("cite_after")
        ask = messages[-1]["content"]
        for part in (self.TOPIC["body"], "S1 - Géo", "cratère", A.LEVELS["difficile"], "écris 3 questions"):
            self.assertIn(part, ask)                      # 3 quotable lines: never more questions than evidence
        self.assertNotIn("Déjà posée ?", ask)          # the model copies from such a list

    def test_every_level_has_an_example_of_each_type(self):
        for level in A.LEVELS:
            self.assertEqual(sorted(x["type"] for x in A.SHOTS[level]), ["input", "multiple", "single"])


class Streaming(Base):
    def test_the_first_question_arrives_while_the_model_is_still_writing(self):
        Fake.reply = json.dumps({"questions": [good(prompt=PROMPTS[i % len(PROMPTS)], evidence=on(i)) for i in range(3)]})
        with self.store.lock:
            self.store.db.execute("DELETE FROM q"); self.store.db.commit()
        Fake.gate.set(); Fake.release.clear(); Fake.hold.set()
        try:
            r = urllib.request.Request(self.base + "/quiz/questions", json.dumps({"topic": "abc123def456-01", "n": 3}).encode(),
                                       {"Content-Type": "application/json"})
            with urllib.request.urlopen(r, timeout=10) as x:
                first = json.loads(x.readline())
                self.assertIn("question", first, "readable although the model has not finished")
                Fake.release.set()
                rest = [json.loads(l) for l in x]
            self.assertEqual(sum("question" in l for l in rest), 2); self.assertTrue(rest[-1]["done"])
        finally:
            Fake.hold.clear(); Fake.release.set()

    def test_a_short_first_round_is_followed_by_a_second(self):
        with self.store.lock:
            self.store.db.execute("DELETE FROM q"); self.store.db.commit()
        Fake.gate.set(); Fake.calls = 0
        Fake.reply = json.dumps({"questions": [good(prompt="Une seule question sur les grands cratères ?")]})
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 3})
        self.assertEqual((code, len(r["questions"]), Fake.calls), (200, 1, 2), "two rounds, never a third")

    def test_top_up_starts_from_unused_lines(self):
        g, seen = A.Generator("http://x", "m", ctx=128000), []

        def call_stream(messages, schema=None, temp=None):
            seen.append(schema["properties"]["questions"]["prefixItems"][0]["properties"]["quote"]["enum"])
            yield '{"questions": [{}]}'
        g.call_stream = call_stream
        body = "\n".join(f"- La phrase numéro {i} parle des cratères et des extinctions (p.{i})." for i in range(1, 9))
        topic = {"id": "x", "title": "T", "course": "c", "sha": "x", "body": body}
        used = {"La phrase numéro 1 parle des cratères et des extinctions"}
        list(g.stream(topic, 1, ["déjà"], used=used))
        self.assertEqual(len(seen[0]), 7); self.assertFalse(used & set(seen[0]))

    def test_a_refill_never_blocks_a_reader(self):
        with mock.patch.object(A.App, "generate", lambda *a: None):
            app = A.App(None, None, None, None)
            t = lambda i: {"id": i}
            self.assertIsNotNone(app.job(t("a"), "moyen", 5, waiting=False))
            self.assertIsNone(app.job(t("b"), "moyen", 5, waiting=False), "one background refill at a time")
            self.assertIsNotNone(app.job(t("c"), "moyen", 5), "a reader always gets a job")

    def test_slides_and_broken_maths_are_rejected(self):
        t = {"sha": "x", "body": "Un cratère de plus de 100 km provoque des extinctions majeures (p.43)."}
        base = dict(type="single", correct=[0], explanation="Parce que.", options=["a b", "c d", "e f"],
                    evidence={"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": 43})
        for bad in [dict(prompt="Quels processus sont présentés sur les diapositives ?"),
                    dict(prompt="Quel diamètre provoque des extinctions majeures ?", options=["$100 km", "c d", "e f"])]:
            with self.subTest(bad), self.assertRaises(ValueError):
                A.validate({**base, **bad}, t)

    def test_items_are_read_as_soon_as_their_object_closes(self):
        text = '{"questions": [{"a": "}{"}, {"b": [1, {"c": 2}]}, {"d": 3}]}'
        self.assertEqual(list(A.json_items(iter(text), "questions")), [{"a": "}{"}, {"b": [1, {"c": 2}]}, {"d": 3}])
        with self.assertRaises(A.Upstream):
            list(A.json_items(iter('{"nope": 1}'), "questions"))


class RateLimited(unittest.TestCase):
    def test_burst_then_429_then_recovery(self):
        rl = A.RateLimit(per_minute=60, burst=3)
        self.assertEqual([rl.take("a", now=0.0) for _ in range(5)], [True, True, True, False, False])
        self.assertTrue(rl.take("b", now=0.0), "another client is unaffected")
        self.assertTrue(rl.take("a", now=2.0), "tokens come back with time")


INPUT_Q = {"type": "input", "prompt": "Quel phénomène cosmique est invoqué pour la crise de la fin du Crétacé ?",
           "accept": ["impact de météorite"], "explanation": "Un impact de météorite à Chicxulub est la cause avancée.",
           "evidence": {"quote": LINES[1], "page": 44}}
NUM_Q = {"type": "input", "prompt": "À partir de quel diamètre un cratère provoque-t-il des extinctions majeures ?",
         "accept": ["100 km"], "explanation": "Au-delà de 100 km, les extinctions sont majeures.",
         "evidence": {"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": 43}}


class Grading(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app.embedder = A.Embedder(f"http://127.0.0.1:{cls.ai.server_port}", "emb", ok=0.6, close=0.4)
        cls.qs = [A.validate(dict(x), cls.topic) for x in (INPUT_Q, NUM_Q)]
        cls.store.add(cls.topic, cls.qs)
        cls.qid, cls.nid = cls.qs[0]["id"], cls.qs[1]["id"]

    def grade(self, qid, answer):
        code, r = self.post("/quiz/grade", {"topic": "abc123def456-01", "id": qid, "answer": answer})
        self.assertEqual(code, 200, r); return r

    def setUp(self):
        Fake.embed_fails = False; Fake.embeds = 0

    def test_exact_answer_needs_no_model(self):
        r = self.grade(self.qid, "C'est un Impact de Météorite !")
        self.assertTrue(r["ok"]); self.assertEqual(r["method"], "texte"); self.assertEqual(Fake.embeds, 0)

    def test_close_meaning_is_accepted_by_the_embedding(self):
        r = self.grade(self.qid, "un impact météoritique")
        self.assertEqual(r["method"], "sens"); self.assertTrue(r["ok"], r); self.assertEqual(r["expected"], ["impact de météorite"])

    def test_unrelated_answer_is_wrong_and_not_close(self):
        r = self.grade(self.qid, "le volcanisme du Deccan")
        self.assertFalse(r["ok"]); self.assertFalse(r["close"], r)

    def test_numbers_are_not_blurred(self):
        self.assertTrue(self.grade(self.nid, "plus de 100 kilomètres, soit 100 km")["ok"])
        r = self.grade(self.nid, "environ 50 km")
        self.assertFalse(r["ok"], r); self.assertEqual(r["score"], 0.0)

    def test_embedding_down_falls_back_to_text_match(self):
        Fake.embed_fails = True
        r = self.grade(self.qid, "la chute d'un astéroïde, jamais vue avant")   # never embedded before: not in the cache
        self.assertEqual((r["ok"], r["method"], r["score"]), (False, "texte", None))
        self.assertTrue(self.grade(self.qid, "impact de météorite")["ok"])

    def test_without_an_embedding_model_text_match_only(self):
        keep, self.app.embedder = self.app.embedder, None
        try:
            self.assertEqual(self.grade(self.qid, "un impact météoritique")["method"], "texte")
        finally:
            self.app.embedder = keep

    def test_bad_grade_requests(self):
        t = "abc123def456-01"
        for body, want in [({"topic": t, "id": self.qid, "answer": "   "}, 400), ({"topic": t, "id": self.qid, "answer": 5}, 400),
                           ({"topic": t, "id": "nope", "answer": "x"}, 404), ({"topic": "zzz", "id": self.qid, "answer": "x"}, 404),
                           ({"topic": t, "id": self.qid}, 400)]:
            with self.subTest(body):
                self.assertEqual(self.post("/quiz/grade", body)[0], want)


class Verdict(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.q = A.validate(dict(INPUT_Q), cls.topic); cls.store.add(cls.topic, [cls.q])

    ITEM = lambda self, ok=False: {"items": [{"topic": "abc123def456-01", "id": self.q["id"], "ok": ok}]}

    def test_a_sentence_that_passes_the_gate_follows_the_code_written_score(self):
        Fake.reply = " Revoir l'impact de Chicxulub (Crises et météorites, p. 44) ."
        code, r = self.post("/quiz/verdict", self.ITEM())
        self.assertEqual(code, 200)
        self.assertEqual(r["text"], "0 bonne réponse sur 1. Revoir l'impact de Chicxulub (Crises et météorites, p. 44).")
        body = Fake.last_body
        self.assertEqual((body["temperature"], body["stop"]), (0, ["\n"]))
        self.assertTrue(body["prompt"].endswith("Ratées : " + LINES[1][:70] + " (Crises et météorites, p. 44).\nBilan :"), body["prompt"][-200:])

    def test_a_sentence_with_a_number_or_a_word_the_questions_do_not_have_is_refused(self):
        for reply in ("Revoir les tests du χ² (p. 30).", "Revoir l'impact de Chicxulub (Crises et météorites, p. 43).",
                      "Revoir l'impact de Chicxulub et la photosynthèse des cyanobactéries.", "Résultat : 2 réponses justes sur 5.", "ok"):
            with self.subTest(reply):
                Fake.reply = reply
                code, r = self.post("/quiz/verdict", self.ITEM())
                self.assertEqual(code, 200)
                self.assertIn("0 bonne réponse sur 1. À relire : Crises et météorites (1 ratée sur 1 ; p. 44", r["text"])

    def test_model_down_gives_the_code_written_bilan(self):
        Fake.reply = None
        code, r = self.post("/quiz/verdict", self.ITEM())
        self.assertEqual(code, 200); self.assertIn("À relire : Crises et météorites", r["text"])

    def test_all_right_needs_no_model(self):
        Fake.reply = "Revoir tout."; before = Fake.calls
        code, r = self.post("/quiz/verdict", self.ITEM(True))
        self.assertEqual((code, r["text"]), (200, "1 bonne réponse sur 1. Toutes les réponses sont justes.")); self.assertEqual(Fake.calls, before)

    def test_gate_rules(self):
        facts = [("loi exponentielle", "Lois continues", [40]), ("degrés de liberté", "Tests du χ²", [30, 31])]
        ok = lambda s: A.bilan_ok(s, facts)
        self.assertTrue(ok("Revoir degrés de liberté (Tests du χ², p. 30-31), puis loi exponentielle (Lois continues, p. 40)."))
        self.assertFalse(ok("Revoir loi exponentielle (p. 40) ; revoir loi exponentielle (p. 40)."))      # repeats itself
        self.assertFalse(ok("Revoir loi exponentielle (Lois continues, p. 40."))                         # unbalanced
        self.assertFalse(ok("Revoir loi exponentielle (p. 41)."))                                        # a page nobody missed
        self.assertFalse(ok("Revoir la loi de Cauchy (p. 40)."))                                         # a notion nobody missed
        self.assertFalse(ok("Revoir tout (p. 40)."))                                                     # no missed notion named

    def test_bad_requests(self):
        self.assertEqual(self.post("/quiz/verdict", {"items": []})[0], 400)
        self.assertEqual(self.post("/quiz/verdict", {"items": "x"})[0], 400)
        self.assertEqual(self.post("/quiz/verdict", {"items": [{"topic": "abc123def456-01", "id": "nope", "ok": False}]})[0], 404)


class ExamStatementTest(unittest.TestCase):
    """Fiches made from exam statements: questions on their organisation are refused, material is shown with the question."""
    BODY = """## À retenir
- Q3 (5 points) : à partir des pinsons de Darwin, comparer les formes de bec, extraire deux ou trois axes de variation principaux (p.1).
## Faits, chiffres, dates, formules
- Points par question : Q1 a 1 ; Q1 b 1 ; Q1 c 1 ; Q1 d 2 ; Q2 5 ; Q3 5 (p.1).
- Figure 1 : phylogénie établie à partir de gènes nucléaires de pommes domestiques et de deux pommes sauvages (p.1).
- Figure 1 : les pommes domestiques se placent près de Malus sieversii, au Kazakhstan et au Xinjiang (p.1).
- Un groupe monophylétique comprend un ancêtre et tous ses descendants (p.2).
"""
    topic = {"body": BODY, "sha": "x"}

    def q(self, **kw):
        base = {"type": "input", "prompt": "Combien de points vaut la question Q1 c de l'exercice 1 ?", "accept": ["1"],
                "explanation": "Le barème le dit.", "evidence": {"quote": "Points par question : Q1 a 1 ; Q1 b 1 ; Q1 c 1 ; Q1 d 2 ; Q2 5 ; Q3 5", "page": 1}}
        base.update(kw)
        return base

    def test_questions_on_the_exam_itself_are_refused(self):
        for prompt in ("Combien de points vaut la question Q1 c de l'exercice 1 ?",
                       "Combien d'axes de variation principaux du bec doit-on extraire à partir des pinsons de Darwin ?",
                       "Que demande l'exercice sur la domestication ?"):
            with self.subTest(prompt), self.assertRaisesRegex(ValueError, "organisation"):
                A.validate(self.q(prompt=prompt, evidence={"quote": "Un groupe monophylétique comprend un ancêtre et tous ses descendants"}), self.topic)

    def test_exam_lines_are_not_evidence_nor_candidates(self):
        with self.assertRaisesRegex(ValueError, "organisation"):
            A.validate(self.q(prompt="Quel nombre figure en face de la troisième entrée du relevé ?"), self.topic)
        self.assertFalse([l for l in A.candidates(self.BODY) if "points" in l or "Q3" in l])

    def test_course_question_needs_no_material(self):
        q = A.validate(self.q(prompt="Que contient un groupe monophylétique en plus de son ancêtre ?", accept=["tous ses descendants"],
                              evidence={"quote": "Un groupe monophylétique comprend un ancêtre et tous ses descendants"}), self.topic)
        self.assertNotIn("context", q)

    def test_material_question_must_show_the_material(self):
        ask = dict(prompt="Dans cette phylogénie, de quelle pomme sauvage les pommes domestiques sont-elles le plus proches ?",
                   type="single", options=["Malus sieversii", "Malus sylvestris", "Malus baccata"], correct=[0],
                   evidence={"quote": "Figure 1 : les pommes domestiques se placent près de Malus sieversii, au Kazakhstan et au Xinjiang"})
        with self.assertRaisesRegex(ValueError, "material that is not shown"):
            A.validate(self.q(**ask), self.topic)
        material = "Figure 1 : phylogénie établie à partir de gènes nucléaires de pommes domestiques et de deux pommes sauvages"
        q = A.validate(self.q(**ask, context=[material]), self.topic)
        self.assertEqual(q["context"], [material])
        with self.assertRaisesRegex(ValueError, "holds the answer"):
            A.validate(self.q(**ask, context=[ask["evidence"]["quote"]]), self.topic)
        with self.assertRaisesRegex(ValueError, "not verbatim"):
            A.validate(self.q(**ask, context=["Une phylogénie inventée de toutes pièces par le modèle"]), self.topic)

    def test_course_wording_is_not_taken_for_exam_instructions(self):
        for prompt in ("Que mesure le Q10 d'une enzyme ?", "Que représentent Q1 et Q3 sur une boîte à moustaches ?",
                       "Combien de points d'inflexion a la courbe de Gauss ?", "Que provoque l'exercice physique sur la glycémie ?",
                       "Que montre l'examen clinique d'un patient anémié ?", "Que dit l'énoncé du théorème de Rolle ?",
                       "Que doit-on comparer pour tester deux moyennes ?", "Qu'est-ce qu'un ordre partiel ?"):
            with self.subTest(prompt):
                self.assertIsNone(A.META_RE.search(prompt))
        self.assertFalse(A.figure_lines("## Faits\n- Tableau périodique : les éléments sont rangés par numéro atomique (p.2)."))
        self.assertTrue(A.figure_lines("## Faits\n- Figure 3 : LOD en fonction de dix régions du génome (p.2)."))

    def test_a_numeric_answer_in_the_material_is_refused(self):
        body = self.BODY + "- Figure 2 : la distance génétique entre dates atteint 0,42 au maximum (p.2).\n"
        with self.assertRaisesRegex(ValueError, "gives the answer away"):
            A.validate(self.q(prompt="Dans ces données, quelle distance génétique maximale sépare les souches ?", accept=["0,42"],
                              evidence={"quote": "Un groupe monophylétique comprend un ancêtre et tous ses descendants"},
                              context=["Figure 2 : la distance génétique entre dates atteint 0,42 au maximum"]), {"body": body, "sha": "x"})

    def test_browser_replays_only_cards_of_this_version(self):
        store = (Path(__file__).parent.parent / "src" / "store.ts").read_text()
        self.assertIn(f'const CHECKS = "{A.PROMPT_VERSION}"', store)

class JudgeTest(unittest.TestCase):
    """The OpenRouter judge keeps only notion/reasoning questions that are correct and clear; no verdict means no question."""
    def gen(self, reply):
        g = A.OpenRouterGenerator(["a/b:free"], "k", None)
        g.calls = 0
        def pieces(body):
            g.calls += 1
            if reply is None:
                raise A.Upstream("down")
            yield json.dumps({"verdicts": reply})
        g._request_pieces = pieces
        return g

    def test_only_course_questions_survive(self):
        topic = {"title": "t", "body": "b"}
        qs = [dict(good(), id=str(i)) for i in range(4)]
        g = self.gen([{"n": 1, "kind": "notion", "correct": True, "clear": True},
                      {"n": 2, "kind": "citation", "correct": True, "clear": True},
                      {"n": 3, "kind": "reasoning", "correct": False, "clear": True}])
        rejected = []
        self.assertEqual([q["id"] for q in g.judge(topic, qs, rejected)], ["0"])
        self.assertEqual(len(rejected), 3)
        self.assertIn("no verdict", rejected[-1])

    def test_partial_verdicts_cost_one_request(self):
        g = self.gen([{"n": "1", "kind": "notion", "correct": True, "clear": True}, {"n": 9, "kind": "notion"}])
        rejected = []
        kept = g.judge({"title": "t", "body": "b"}, [dict(good(), id="0"), dict(good(), id="1")], rejected)
        self.assertEqual([q["id"] for q in kept], ["0"])
        self.assertEqual(g.calls, 1)

    def test_unavailable_judge_serves_nothing(self):
        rejected = []
        g = self.gen(None)
        self.assertEqual(g.judge({"title": "t", "body": "b"}, [dict(good(), id="0")], rejected), [])
        self.assertEqual(g.calls, 2)
        self.assertEqual(rejected, ["judge unavailable"])

class Runtime(Base):
    """What a student feels: bytes on the wire, work not repeated, answers that need no model."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.static = Path(cls.tmp.name) / "dist"
        (cls.static / "assets").mkdir(parents=True)
        (cls.static / "index.html").write_text("<html>" + "x" * 3000 + "</html>")
        (cls.static / "assets" / "app-abc.js").write_text("let a = 1;\n" * 2000)
        cls.app.static = cls.static

    def get(self, path, **headers):
        r = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(r) as x:
                return x.status, dict(x.headers), x.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_json_is_gzipped_only_when_asked_and_decodes_to_the_same_bytes(self):
        with mock.patch.object(A, "GZIP_MIN", 10):          # the one-fiche fixture is under the real threshold
            self.get("/quiz/topics")
            _, h0, plain = self.get("/quiz/topics", **{"Accept-Encoding": "identity"})
            self.assertNotIn("Content-Encoding", h0)
            s, h, packed = self.get("/quiz/topics", **{"Accept-Encoding": "gzip"})
        self.assertEqual((s, h["Content-Encoding"], h["Vary"]), (200, "gzip", "Accept-Encoding"))
        self.assertEqual(gzip.decompress(packed), plain); self.assertLess(len(packed), len(plain))

    def test_etag_revalidates_with_no_body(self):
        _, h, _ = self.get("/quiz/topics", **{"Accept-Encoding": "gzip"})
        self.assertIn("ETag", h)
        s, h2, body = self.get("/quiz/topics", **{"Accept-Encoding": "gzip", "If-None-Match": h["ETag"]})
        self.assertEqual((s, body), (304, b"")); self.assertEqual(h2["ETag"], h["ETag"])

    def test_tree_and_coverage_are_built_once_until_something_changes(self):
        a, c = self.app.tree_json(), self.app.coverage_json()
        had = json.loads(c)["total"]["questions"]
        self.assertIs(a, self.app.tree_json()); self.assertIs(c, self.app.coverage_json())
        self.store.add(self.topic, [A.validate(good(prompt="Quel cratère marque la fin du Crétacé ?", evidence=on(5)), self.topic)])
        self.assertIsNot(c, self.app.coverage_json()); self.assertIsNot(a, self.app.tree_json())
        self.assertEqual(json.loads(self.app.coverage_json())["total"]["questions"], had + 1)

    def test_static_files_are_gzipped_and_only_the_page_revalidates(self):
        s, h, packed = self.get("/assets/app-abc.js", **{"Accept-Encoding": "gzip"})
        self.assertEqual(h["Content-Encoding"], "gzip"); self.assertNotIn("ETag", h)
        self.assertIn("immutable", h["Cache-Control"]); self.assertIn(b"let a = 1;", gzip.decompress(packed))
        s, h, _ = self.get("/", **{"Accept-Encoding": "gzip"})
        self.assertIn("ETag", h)
        self.assertEqual(self.get("/", **{"If-None-Match": h["ETag"], "Accept-Encoding": "gzip"})[0], 304)

    def test_non_answers_are_recognised_and_real_ones_are_not(self):
        for x in ("je ne sais pas", "Je sais pas.", "?", "...", "jsp", "aucune idée", "rien", "  "):
            with self.subTest(x):
                self.assertTrue(A.non_answer(x))
        for x in ("impact de météorite", "non", "oui", "le CO2", "0", "ADN polymérase"):
            with self.subTest(x):
                self.assertFalse(A.non_answer(x))

    def test_grader_is_not_asked_for_non_answers_or_the_same_answer_twice(self):
        class Stub:
            calls = 0
            def grade(self, prompt, answer, accept):
                Stub.calls += 1
                return {"ok": False, "close": False, "score": None, "method": "sens"}
        q = A.validate({"type": "input", "prompt": "Comment nomme-t-on la cicatrice géologique laissée par un impact ?",
                        "accept": ["astroblème"], "explanation": "Définition.",
                        "evidence": {"quote": LINES[6], "page": 43}}, self.topic)
        self.store.add(self.topic, [q])
        keep, self.app.grader = self.app.grader, Stub()
        try:
            ask = lambda a: self.post("/quiz/grade", {"topic": "abc123def456-01", "id": q["id"], "answer": a})[1]
            self.assertFalse(ask("je ne sais pas")["ok"]); self.assertEqual(Stub.calls, 0)
            ask("un cratère"); ask("Un  cratère"); self.assertEqual(Stub.calls, 1)
            ask("un volcan"); self.assertEqual(Stub.calls, 2)
            self.assertTrue(ask("astroblème")["ok"]); self.assertEqual(Stub.calls, 2)
        finally:
            self.app.grader = keep

    def test_warm_up_is_sent_once_in_a_while(self):
        g = A.DecisionGrader("http://10.0.0.1:9")
        with mock.patch.object(g, "_ping") as ping:
            self.assertTrue(g.warm()); self.assertFalse(g.warm())
            for _ in range(50):
                if ping.called:
                    break
                time.sleep(0.02)
            self.assertEqual(ping.call_count, 1)
        self.assertEqual(A.App.warm(types.SimpleNamespace(grader=None)), {"ok": False})

    def test_bilan_names_the_notions_and_counts_the_misses_without_a_model(self):
        t = self.topic
        q = A.validate(good(prompt="Comment nomme-t-on la cicatrice laissée par un impact ?", options=["astroblème", "cratère", "caldeira"],
                            correct=[0], evidence={"quote": LINES[6], "page": 43}), t)
        self.assertEqual(A.notion_of(t, q), "astroblème")
        self.assertIsNone(A.notion_of(t, {"prompt": "Quelle vitesse ?", "evidence": {"quote": "rien de commun ici"}}))
        text = A.plain_bilan(1, 3, {"Crises et météorites": [43, 44], "Autre fiche": []},
                             {"Crises et météorites": {"asked": 2, "missed": 2, "notions": ["astroblème"]}, "Autre fiche": {"asked": 1, "missed": 0, "notions": []}})
        self.assertIn("1 bonne réponse sur 3. À relire : Crises et météorites (2 ratées sur 2 ; p. 43, 44 ; notions : astroblème)", text)
        self.assertLess(text.index("Crises"), text.index("Autre fiche"))

    def test_bilan_never_calls_the_model_when_switched_off(self):
        q = A.validate(good(), self.topic); self.store.add(self.topic, [q])
        Fake.reply = "Revoir quelque chose."
        before = getattr(Fake, "last_body", None)
        self.app.model_bilan = False
        try:
            code, r = self.post("/quiz/verdict", {"items": [{"topic": "abc123def456-01", "id": q["id"], "ok": False}]})
        finally:
            self.app.model_bilan = True
        self.assertEqual(code, 200); self.assertIn("À relire : Crises et météorites (1 ratée sur 1 ; p. 43", r["text"])
        self.assertIs(getattr(Fake, "last_body", None), before)


class Angles(Base):
    """A notion asked under several angles: the cache keeps them, a series mixes them, a miss brings the notion back differently."""

    def q(self, prompt, line, angle=None, notion=None, **kw):
        extra = {k: v for k, v in (("angle", angle), ("notion", notion)) if v}
        return A.validate(good(prompt=prompt, evidence=on(line), **extra, **kw), self.topic)

    def test_angle_and_notion_are_checked_and_kept(self):
        q = self.q("Pourquoi un très grand cratère cause-t-il des extinctions ?", 0, "why", "extinctions par impact")
        self.assertEqual((q["angle"], q["notion"]), ("why", "extinctions par impact"))
        for bad in ({"angle": "wat"}, {"notion": "x"}, {"notion": 5}):
            with self.subTest(bad), self.assertRaises(ValueError):
                A.validate(good(**bad), self.topic)
        self.assertNotIn("angle", A.validate(good(), self.topic))

    def test_same_line_is_kept_once_per_angle(self):
        opts = dict(options=["une cicatrice", "un volcan", "une faille"], correct=[0])
        a = self.q("Comment nomme-t-on la cicatrice géologique d'un impact sur une planète ?", 6, "def", **opts)
        b = self.q("Pourquoi un astroblème garde-t-il la trace d'un impact ancien ?", 6, "why", **opts)
        c = self.q("Pour quelle raison la trace d'un impact finit-elle par disparaître ?", 6, "why", **opts)
        kept = [q["id"] for q in self.store.add(self.topic, [a, b, c])]
        self.assertEqual(kept, [a["id"], b["id"]])

    def test_series_spreads_notions_then_angles_and_brings_a_missed_notion_back_differently(self):
        pool = [self.q("Quel diamètre de cratère donne des extinctions majeures ?", 0, "def", "cratères et extinctions"),
                self.q("Pourquoi les cratères anciens sont-ils rarement visibles aujourd'hui ?", 5, "why", "cratères et extinctions"),
                self.q("Quel cratère marque la limite entre Crétacé et Paléogène ?", 1, "def", "limite K-Pg"),
                self.q("Quel élément chimique signe l'origine extraterrestre d'un impact ?", 2, "def", "limite K-Pg"),
                self.q("Pourquoi des poussières d'impact bloquent-elles la photosynthèse ?", 3, "why", "poussières et photosynthèse")]
        got = A.pick_series(pool, set(), 3)
        self.assertEqual([notion_of_ for notion_of_ in (q["notion"] for q in got)],
                         ["cratères et extinctions", "poussières et photosynthèse", "limite K-Pg"])   # new notion, and a new angle before a repeat
        back = A.pick_series(pool, {pool[0]["id"]}, 2, revisit={pool[0]["id"]})
        self.assertEqual(back[0]["id"], pool[1]["id"])             # same notion, the other angle, first
        self.assertEqual(A.pick_series(pool, {q["id"] for q in pool}, 3), [])

    def test_revisit_over_http(self):
        a = self.q("Quel diamètre de cratère donne des extinctions majeures ?", 0, "def", "cratères et extinctions")
        b = self.q("Pourquoi les cratères anciens sont-ils rarement visibles aujourd'hui ?", 5, "why", "cratères et extinctions")
        c = self.q("Quel cratère marque la limite entre Crétacé et Paléogène ?", 1, "def", "limite K-Pg")
        self.store.add(self.topic, [a, b, c])
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 1, "seen": [a["id"]], "revisit": [a["id"]]})
        self.assertEqual(code, 200); self.assertEqual([q["id"] for q in r["questions"]], [b["id"]])


class WholeCourse(Base):
    """Random questions across every fiche of a course, from the cache."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (Path(cls.tmp.name) / "t" / "b.md").write_text(TOPIC.replace("abc123def456-01", "abc123def456-02").replace("Crises et météorites", "Autres crises"))
        cls.topic2 = cls.app.topics.all()["abc123def456-02"]

    def q(self, topic, prompt, line, **extra):
        return A.validate(good(prompt=prompt, evidence=on(line), **extra), topic)

    def fill(self):
        self.store.add(self.topic, [self.q(self.topic, "Quel diamètre de cratère donne des extinctions majeures ?", 0),
                                    self.q(self.topic, "Quel cratère marque la limite entre Crétacé et Paléogène ?", 1, options=["Chicxulub", "Vredefort", "Sudbury"], correct=[0])])
        self.store.add(self.topic2, [self.q(self.topic2, "Quel élément chimique signe l'origine extraterrestre d'un impact ?", 2, options=["L'iridium", "Le fer", "Le carbone"], correct=[0]),
                                     self.q(self.topic2, "Quel processus biologique est bloqué par les poussières d'un impact ?", 3, options=["La photosynthèse", "La respiration", "La digestion"], correct=[0])])

    def test_a_series_takes_one_question_per_fiche_and_names_the_fiche_of_each(self):
        self.fill()
        for _ in range(5):                      # random order, the property holds every time
            code, r = self.post("/quiz/questions", {"course": "s5-bio", "n": 2, "seen": []})
            self.assertEqual(code, 200)
            self.assertEqual(len(r["questions"]), 2)
            self.assertEqual({q["topic"] for q in r["questions"]}, {"abc123def456-01", "abc123def456-02"})
        self.assertGreaterEqual(r["pool"], 4)

    def test_seen_questions_are_not_asked_again_and_the_series_ends_when_the_pool_does(self):
        self.fill()
        ids = [q["id"] for t in (self.topic, self.topic2) for q in self.store.pool(t)]
        code, r = self.post("/quiz/questions", {"course": "s5-bio", "n": 8, "seen": ids[:3]})
        got = [q["id"] for q in r["questions"]]
        self.assertEqual(code, 200); self.assertTrue(got); self.assertFalse(set(got) & set(ids[:3])); self.assertLessEqual(set(got), set(ids))
        code, r = self.post("/quiz/questions", {"course": "s5-bio", "n": 8, "seen": ids})
        self.assertEqual(code, 404); self.assertIn("pour cette classe", r["error"])

    def test_unknown_course_and_bad_level(self):
        self.assertEqual(self.post("/quiz/questions", {"course": "nope", "n": 2})[0], 404)
        self.assertEqual(self.post("/quiz/questions", {"course": "s5-bio", "n": 2, "difficulty": "x"})[0], 400)

    def test_a_missed_notion_comes_back_first_across_fiches(self):
        a = self.q(self.topic, "Pourquoi un très grand cratère cause-t-il des extinctions ?", 4, angle="why", notion="extinctions par impact")
        b = self.q(self.topic2, "Quel diamètre de cratère donne des extinctions majeures ?", 0, angle="def", notion="extinctions par impact")
        c = self.q(self.topic2, "Quel cratère marque la limite entre Crétacé et Paléogène ?", 1, angle="def", notion="limite K-Pg", options=["Chicxulub", "Vredefort", "Sudbury"], correct=[0])
        self.store.add(self.topic, [a]); self.store.add(self.topic2, [b, c])
        d = self.q(self.topic, "Quel élément chimique est enrichi dans la couche limite ?", 2, angle="def", notion="limite K-Pg", options=["L'iridium", "Le fer", "Le carbone"], correct=[0])
        self.store.add(self.topic, [d])
        code, r = self.post("/quiz/questions", {"course": "s5-bio", "n": 1, "seen": [b["id"]], "revisit": [b["id"]]})
        self.assertEqual([q["id"] for q in r["questions"]], [a["id"]])            # same notion, another angle, though another fiche


if __name__ == "__main__":
    unittest.main()


class CoverageTest(unittest.TestCase):
    def test_share_of_knowledge_lines_cited_by_cached_questions(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "t").mkdir(); (d / "t" / "a.md").write_text(TOPIC)
            ts = A.Topics(d / "t"); t = ts.all()["abc123def456-01"]
            store = A.Store(str(d / "q.sqlite")); app = A.App(ts, store, None, None)
            empty = app.coverage()["total"]
            self.assertEqual((empty["lines"], empty["covered"], empty["with_questions"], empty["coverage"]), (8, 0, 0, 0.0))
            store.add(t, [A.validate(good(), t)])
            store.add({**t, "sha": "old"}, [A.validate(good(prompt="Quelle taille de cratère cause des extinctions majeures ?"), t)])
            cov = app.coverage()
            self.assertEqual({k: cov["total"][k] for k in ("fiches", "with_questions", "full", "questions", "lines", "covered")},
                             {"fiches": 1, "with_questions": 1, "full": 0, "questions": 1, "lines": 8, "covered": 1})
            self.assertEqual(cov["total"]["coverage"], 0.125)
            self.assertEqual(cov["courses"][0]["id"], "s5-bio")
            self.assertEqual(cov["fiches"][0]["covered"], 1)


class OnePerLineTest(unittest.TestCase):
    def test_a_second_question_on_the_same_line_is_neither_stored_nor_served(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "t").mkdir(); (d / "t" / "a.md").write_text(TOPIC)
            ts = A.Topics(d / "t"); t = ts.all()["abc123def456-01"]
            store = A.Store(str(d / "q.sqlite"))
            a = A.validate(good(), t)
            b = A.validate(good(prompt="Au-delà de quelle taille un cratère entraîne-t-il des extinctions majeures ?"), t)
            self.assertEqual([q["id"] for q in store.add(t, [a])], [a["id"]])
            self.assertEqual(store.add(t, [b]), [])
            self.assertEqual([q["id"] for q in store.pool(t)], [a["id"]])


class SameQuestionTest(unittest.TestCase):
    """A series never asks the same thing twice in other words; a distinct term keeps two questions apart."""
    def q(self, prompt, answer):
        return {"prompt": prompt, "accept": [answer]}

    def test_rewordings_are_the_same_question(self):
        for a, b in [(self.q("Une cytosine est désaminée spontanément. Quelle base canonique remplace la cytosine lors de la réplication suivante ?", "thymine"),
                      self.q("Quelle base résulte de la désamination de la cytosine ?", "uracile")),
                     (self.q("Quelle conséquence peut avoir la dépurination d'une purine sur l'ADN ?", "site abasique"),
                      self.q("Quelle conséquence peut avoir la dépurination sur l'ADN ?", "délétion")),
                     (self.q("Avec quelle base canonique la O-6-éthylguanine s'apparie-t-elle lors de la réplication ?", "thymine"),
                      self.q("Avec quelle base la O-6-éthylguanine s'apparie-t-elle ?", "thymine"))]:
            with self.subTest(b["prompt"]):
                self.assertTrue(A.same_question(a, b))

    def test_a_distinct_term_is_another_question(self):
        for a, b in [(self.q("Quelle est la définition d'une transition parmi les substitutions de bases ?", "purine par purine"),
                      self.q("Quelle est la définition d'une transversion parmi les substitutions de bases ?", "purine par pyrimidine")),
                     (self.q("Avec quelle base canonique la 8-oxo-7-hydrodésoxyguanosine s'apparie-t-elle ?", "adénine"),
                      self.q("Avec quelle base canonique la O-6-éthylguanine s'apparie-t-elle lors de la réplication ?", "thymine"))]:
            with self.subTest(b["prompt"]):
                self.assertFalse(A.same_question(a, b))
