# The question bank

`bank.py lines` -> writers (`bank.py free`, and Claude subagents with the prompt below) -> `bank.py check` ->
a reviewer that wrote none of the atoms -> `bank.py load`.

## Writer (subagent)

```
Read build/bank/in/<topic>.json (numbered lines of a French course sheet). Write build/bank/atoms/<topic>.haiku.json:
{"atoms":[{"lines":[3],"level":1,"q":"...","answers":["..."],"wrong":["...","...","...","..."],"why":"..."}]}
French. EVERY line must be tested: each fact, definition, number and mechanism, 2 to 4 questions per rich line, at
levels 1 (recall), 2 (understand or apply), 3 (link facts, reason on a new case). Each question stands alone (never
"the sheet", "the course", "the page", "the figure"), has an indisputable answer from the lines, and 3 to 5 wrong
answers that are real student confusions, of the same form as the right one. 1 to 3 answers, all correct.
"lines" = the line numbers that justify it. LaTeX between $. Write them yourself, no scripts.
```

## Reviewer (a different subagent)

```
Read build/bank/todo/<topic>.json: numbered course lines and atoms. Judge EVERY atom against its lines, yourself.
Reject if: a listed answer is not established by the lines; a "wrong" answer is actually correct or defensible;
the question is ambiguous, gives its answer away, needs the sheet to be understood, asks about a source, author
citation or page number as such, is in bad French, or wrong answers are absurd. Write
build/bank/review/<topic>.json: {"<atom id>": "ok" or "<short reason>", ...} with one entry per atom.
```
