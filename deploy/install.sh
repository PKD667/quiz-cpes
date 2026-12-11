#!/usr/bin/env bash
# Install (or update) the quiz as a systemd USER unit of pkd on camarade. Nothing in the `servers` repo is touched.
# Run from the repo root on the Mac:  deploy/install.sh        (HOST=pkd@camarade by default; /home is NFS, root cannot write it)
set -euo pipefail
HOST="${HOST:-pkd@camarade}"; DEST=code/quiz-cpes
SSH="ssh -o ConnectTimeout=15"
$SSH "$HOST" "mkdir -p $DEST ~/.config/systemd/user ~/.local/share/quiz-cpes"
rsync -a --delete -e "$SSH" --exclude node_modules --exclude dist --exclude .git --exclude build --exclude graph \
  --exclude topics --exclude e2e --exclude '*.pyc' --exclude __pycache__ ./ "$HOST:$DEST/"
[ -d topics ] && rsync -a --delete -e "$SSH" topics/ "$HOST:$DEST/topics/"
# the build runs on camarade, not on the Mac
$SSH "$HOST" "cd $DEST && nix-shell -p nodejs_22 --run 'npm ci --no-audit --no-fund >/dev/null && npm run build' 2>&1 | grep -E 'error|built in' || true"
$SSH "$HOST" "cp $DEST/deploy/quiz-cpes.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable quiz-cpes.service 2>&1 | tail -1 && systemctl --user restart quiz-cpes.service"
sleep 3
$SSH "$HOST" "systemctl --user is-active quiz-cpes.service; curl -s 127.0.0.1:8787/quiz/health; echo"
