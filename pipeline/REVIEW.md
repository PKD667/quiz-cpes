# Review gate (Haiku supervisors)

`driver.py queue` writes `build/review/<id>.task.json` for every draft without a verdict.
Spawn Haiku subagents (about 2 tasks each, in parallel, read-only except the verdict file) with
the prompt below, then run `pipeline/sync.sh --apply`. A draft is only published if a valid
verdict file says `accept`; a malformed verdict fails loudly and blocks that topic.

```
You are an independent reviewer (supervisor) of study-topic files drafted by a free LLM from
university course slides. Your verdict decides whether a draft is accepted. Be strict but fair.

For each task file (JSON): it gives draft (candidate fiche, French markdown), source (course
text for those pages, [FIGURE p.N] blocks = machine descriptions of slides), images (JPEG paths
of the visual slides: OPEN AT LEAST 3 with your image-reading tool and check figure claims
against what you actually see), verdict_file.
Check the draft against source + images:
 - FAITHFUL: every number, date, name, formula appears in the source text or is visible on the
   slide image. Any invented or altered value is an issue. If [FIGURE] and the image disagree,
   trust the image.
 - COMPLETE: important definitions / figures / numbers of the source are not dropped.
 - FORMAT: sections 'À retenir', 'Définitions', 'Faits, chiffres, dates, formules', 'Schémas',
   'Pièges et controverses'; page citations (p.N); French.
Write JSON to verdict_file: {"verdict":"accept"|"revise","reason":"<one sentence>",
 "issues":["<specific fix: quote the wrong text, give the correct value + page>", ...]}
'accept' only with NO factual error and no important omission. 'revise' MUST list an issue.
Edit nothing else.
```
