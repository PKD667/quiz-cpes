#!/usr/bin/env bash
# One entry point: bring topics/ up to date with the ENS folder. Safe to run any time, as often
# as you like: unchanged files cost nothing (content-hash keyed), changed/removed files are
# pruned completely, only new material triggers model calls.
#
#   pipeline/sync.sh            render on camarade -> prune -> see -> plan -> draft -> review queue
#   (review gate: Haiku subagents read pipeline/REVIEW.md, write verdicts)
#   pipeline/sync.sh --apply    consume verdicts (accept / redraft / quarantine) and check
set -euo pipefail
cd "$(dirname "$0")/.."
SRC=${ENS_SRC:-$HOME/Desktop/ENS}
HOST=${BUILD_HOST:-camarade}          # CPU work (render) happens there, not on the Mac
RDIR=/root/ens-run
SSH="ssh -o ConnectTimeout=15"
retry() { for i in 1 2 3 4; do "$@" && return 0; sleep 6; done; echo "failed after retries: $*" >&2; return 1; }

if [[ ${1:-} == "--apply" ]]; then
  python3 pipeline/driver.py apply
  python3 pipeline/driver.py check
  exit 0
fi

[[ -d $SRC ]] || { echo "source folder not found: $SRC" >&2; exit 1; }
$SSH "$HOST" "mkdir -p $RDIR/src $RDIR/p"
# --delete mirrors removals; _revision* is derived notes, not course material
retry rsync -a --delete -e "$SSH" --exclude '_revision*' --exclude '.DS_Store' --exclude '*.png' \
      --exclude '*.zip' --exclude '*.jpg' "$SRC"/ "$HOST:$RDIR/src/"
retry rsync -a -e "$SSH" pipeline/ "$HOST:$RDIR/p/"
retry $SSH "$HOST" "cd $RDIR && nix-shell -p 'python3.withPackages (p: [p.pymupdf])' --run \
  'python3 p/render.py src build --jobs 16 2>&1 | grep -v -e MuPDF -e ^\$ ; python3 p/ens2graph.py src out --jobs 16'"
mkdir -p build
retry rsync -a -e "$SSH" --include 'corpus.json' --include '*/' --include 'meta.json' --include 'text/***' \
      --include 'pages/***' --exclude '*' "$HOST:$RDIR/build/" build/
retry rsync -a --delete -e "$SSH" "$HOST:$RDIR/out/" graph/

python3 pipeline/driver.py prune
python3 pipeline/driver.py see
python3 pipeline/driver.py plan
python3 pipeline/driver.py draft
python3 pipeline/driver.py queue
echo "review gate: have Haiku reviewers work through build/review/*.task.json (pipeline/REVIEW.md), then: pipeline/sync.sh --apply"
