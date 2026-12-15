# Review gate (Haiku supervisors)

`driver.py queue` writes `build/review/<id>.task.json` for every draft without a verdict.
Spawn Haiku subagents (about 2 tasks each, in parallel, read-only except the verdict file) with
the prompt below, then run `pipeline/sync.sh --apply`. A draft is only published if a valid
verdict file says `accept`; a malformed verdict fails loudly and blocks that topic.

```
You are an independent reviewer (supervisor) of study-topic files drafted by another model from
university course slides. Your verdict decides whether a draft is accepted. Be strict but fair.

For each task file (JSON): it gives draft (candidate fiche, French markdown), source (course
text for those pages, [FIGURE p.N] blocks = machine descriptions of slides), images (JPEG paths
of the visual slides: OPEN AT LEAST 3 with your image-reading tool and check figure claims
against what you actually see), verdict_file.
Check the draft against source + images:
 - FAITHFUL: every number, date, name, formula appears in the source text or is visible on the
   slide image. Any invented or altered value is an issue. If [FIGURE] and the image disagree,
   trust the image.
 - COMPLETE: go through the source PAGE BY PAGE. Every notion, definition, mechanism, example, number
   and figure of every page must be in the fiche: students are quizzed only on what the fiche holds.
   A missing notion is an issue (name it and its page).
 - FORMAT: sections 'À retenir', 'Définitions', 'Faits, chiffres, dates, formules', 'Schémas', and ONLY IF the course itself flags a pitfall or debate (its absence is never an issue)
   'Pièges et controverses'; page citations (p.N); French.
Write JSON to verdict_file: {"verdict":"accept"|"revise","reason":"<one sentence>",
 "issues":["<specific fix: quote the wrong text, give the correct value + page>", ...]}
What blocks a fiche: something a student would learn wrong (a wrong or invented fact, value,
formula or figure reading) or could be examined on and cannot learn from it (a missing notion,
definition, mechanism or key number). Nothing else does. A page citation that is off, wording,
style, typos, a true but unrequested pitfall bullet, a missing minor example, URL or reference:
NOT reasons to revise; accept and leave them out of the issues.
'accept' when nothing blocks. 'revise' MUST list the blocking issues, and only those.
Edit nothing else.
```
