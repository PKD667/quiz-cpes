"""Backend tests: python3 -m unittest server/test_app.py  (stdlib only, fake AI endpoint)."""
import json, math, os, sys, tempfile, zlib, threading, unittest, urllib.request, urllib.error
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
"""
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
        self.assertIs(q["visualChecked"], True)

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
        qs = [good(prompt=f"Question numéro {i} sur le diamètre des cratères ?") for i in range(6)]
        Fake.reply = json.dumps({"questions": qs})
        code, r = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 3})
        self.assertEqual(code, 200); self.assertEqual(len(r["questions"]), 3); self.assertEqual(Fake.calls, 1)
        seen = [q["id"] for q in r["questions"]]
        code, r2 = self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 3, "seen": seen})
        self.assertEqual(code, 200)
        self.assertFalse(set(seen) & {q["id"] for q in r2["questions"]})

    def test_cached_questions_are_not_held_up_by_a_running_generation(self):
        import time
        Fake.reply = json.dumps({"questions": [good(prompt=f"Question numéro {i} sur les cratères ?") for i in range(6)]})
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
        Fake.reply = json.dumps({"questions": [good(prompt=f"Question numéro {i} sur les cratères ?") for i in range(6)]})
        self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 2})          # fills the pool, 1 model call
        Fake.gate.clear()
        for _ in range(6):
            self.post("/quiz/questions", {"topic": "abc123def456-01", "n": 5})      # each would start a refill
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
        self.assertEqual(i["accept"], ["quatre"])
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
        Fake.reply = json.dumps({"questions": [good(prompt=f"Question numéro {i} sur les cratères ?") for i in range(3)]})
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
           "evidence": {"quote": "Un cratère de plus de 100 km provoque des extinctions majeures", "page": 43}}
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

    def test_paragraph_is_built_from_the_missed_questions(self):
        Fake.reply = "Bravo pour cette série. Revois les impacts de météorites, surtout le seuil de 100 km (p.43). La prochaine fois, relis la fiche avant de commencer."
        code, r = self.post("/quiz/verdict", {"items": [{"topic": "abc123def456-01", "id": self.q["id"], "ok": False}]})
        self.assertEqual(code, 200); self.assertIn("100 km", r["text"])
        sent = Fake.last_body["messages"][1]["content"]
        self.assertIn("0 bonnes réponses sur 1", sent); self.assertIn("Un cratère de plus de 100 km", sent)
        self.assertNotIn("response_format", Fake.last_body)

    def test_markdown_is_stripped_and_length_capped(self):
        Fake.reply = "**Bien joué** " + "mot " * 400
        code, r = self.post("/quiz/verdict", {"items": [{"topic": "abc123def456-01", "id": self.q["id"], "ok": True}]})
        self.assertEqual(code, 200); self.assertNotIn("*", r["text"]); self.assertLessEqual(len(r["text"]), 900)

    def test_unusable_reply_and_bad_requests(self):
        Fake.reply = "ok"
        item = {"topic": "abc123def456-01", "id": self.q["id"], "ok": True}
        self.assertEqual(self.post("/quiz/verdict", {"items": [item]})[0], 502)
        self.assertEqual(self.post("/quiz/verdict", {"items": []})[0], 400)
        self.assertEqual(self.post("/quiz/verdict", {"items": "x"})[0], 400)
        self.assertEqual(self.post("/quiz/verdict", {"items": [{"topic": "abc123def456-01", "id": "nope", "ok": False}]})[0], 404)


if __name__ == "__main__":
    unittest.main()
