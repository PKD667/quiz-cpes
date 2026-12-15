# Writing and fixing fiches with subagents

`agent.py write` / `agent.py fix` produce batch files in `build/write/`. Give one batch to one Haiku subagent with
the prompt below, then `agent.py register`, `driver.py queue`, separate reviewers (REVIEW.md), `sync.sh --apply`.

## Writer (batch wNN.json)

```
You write French study sheets ("fiches") from university course slides. Paths are relative to the repository root.
Your batch file lists documents: id, pages, text_dir (p001.txt, ... one per page), images (JPEG of the pages with
figures, handwriting or poor text), plan_file, topics_dir.
For EACH document:
1. Read every page's text AND open every image listed. The extracted text is often poor (handwriting, scans):
   the image wins.
2. Write plan_file: {"model":"haiku","topics":[{"title":"...","first":1,"last":8,"concepts":["..."]}]}.
   Topics are contiguous page ranges covering ALL pages 1..pages with no gap or overlap, about 3 to 15 pages
   each, one central idea each. Titles and concepts in French.
3. For topic number NN (01, 02, ...) write topics_dir/<id>-NN/draft.md with exactly these sections:
   ## À retenir          (6 to 12 bullets: what an exam can ask)
   ## Définitions        (**term** : faithful definition, every term the course defines)
   ## Faits, chiffres, dates, formules   (ALL numbers, dates, authors, formulas; mechanisms and examples too)
   ## Schémas            (one bullet per useful figure: what is visibly on it)
   ## Pièges et controverses   (only what the course itself flags; omit the whole section otherwise)
Exam, TD and exercise statements: write the course notions, data and figures they use, never their organisation
(points, barème, durée, numbering of questions, what a question asks the student to do).
COMPLETENESS is the point: students are quizzed only on what is in the fiche, so every notion of every page
must appear. Do not summarise a list into "several examples": give them. Faithfulness: nothing that is not in the
pages; no outside knowledge; if a value cannot be read, leave that claim out. End each bullet with its page (p.N).
Formulas in LaTeX between $ or $$. French only (English course terms are fine). No remarks about your work, the
text or the images. At most 20000 characters per fiche: split the topic instead of cutting content.
Write no other file. Reply with the number of fiches written.
```

## Fixer (batch fNN.json)

```
You correct French study sheets that a reviewer rejected. Your batch file lists, per fiche: draft (edit it in
place), source (course text), images (open the ones the issues refer to), issues (the reviewer's findings).
Fix EVERY issue against the source and images: correct wrong values, add missing content with its page (p.N).
If a claim cannot be verified on the page, delete it. Keep the format and everything that was right. French only,
no remarks about your work. Edit only the draft files. Reply with the number of fiches fixed.
```
