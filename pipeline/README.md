# ENS -> topic files

**Rerun it whenever the ENS folder changes: `pipeline/sync.sh`.** Everything is keyed by file
content hash, so unchanged documents cost nothing, new ones are processed, and changed or
removed ones are pruned completely (`driver.py prune`: derived data, drafts, published topics,
review files). Bump `PROMPT_VERSION` in `driver.py` to regenerate everything after a prompt change.
Review gate and the reviewer prompt: `REVIEW.md`. Stages and design: `../ARCHITECTURE.md`.

## Skeleton graph (`ens2graph.py`)

`ens2graph.py SRC OUT` turns the ENS course tree into one Markdown node per document
(frontmatter: source, kind, sha256, status) plus an `index.md` per course and a root
index, linked with `[[wikilinks]]`. Deterministic, no model. Rebuilds the tree whole.

Statuses are honest: `ok`, `no-text` (scan/figure-only, needs OCR), `error`, `skipped`
(ods/xlsx/aux/log...). Nothing is silently empty. `manifest.json` lists every file.

Run on camarade (not the Mac):

    rsync -a --exclude '_revision*' --exclude '*.png' --exclude '*.zip' ~/Desktop/ENS/ camarade:/root/ens-run/src/
    ssh camarade 'cd /root/ens-run && nix-shell -p "python3.withPackages (p: [p.pymupdf])" --run "python3 p/ens2graph.py src out --jobs 16"'

The script refuses an output path inside `~/learn` (the Obsidian vault): this graph is
never merged with it. Known limit: math in PDFs comes out as broken text; the LaTeX
sources (`.tex`) are the clean source where they exist.
