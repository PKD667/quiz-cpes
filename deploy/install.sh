#!/usr/bin/env bash
# Update the running quiz on camarade; keep its course files and old release.
# From the repo root: QUIZ_FIREWALL_READY=1 deploy/install.sh (HOST=pkd@camarade by default).
# RELEASE_CHECK=1 only builds, with no change to the running app.
set -euo pipefail
HOST=${HOST:-pkd@camarade}
socket_dir=$(mktemp -d /tmp/quiz-deploy.XXXXXXXX)
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=35 -o ConnectionAttempts=2
     -o ControlMaster=auto -o ControlPersist=90 -o "ControlPath=$socket_dir/sock")
health=http://192.168.1.154:8787/quiz/health
stage=
cleanup() {
  [[ -z "$stage" ]] || "${SSH[@]}" "$HOST" "rm -rf -- $(printf %q "$stage")" || true
  "${SSH[@]}" -O exit "$HOST" >/dev/null 2>&1 || true
  rmdir "$socket_dir" 2>/dev/null || true
}
trap cleanup EXIT
# node_modules creates thousands of small files: build on scratch, not NFS.
stage=$("${SSH[@]}" "$HOST" 'mktemp -d /var/tmp/quiz-cpes-stage.XXXXXXXX')
rsync -a -e "${SSH[*]}" --exclude .git --exclude node_modules --exclude dist --exclude build --exclude graph \
  --exclude topics --exclude e2e --exclude '*.pyc' --exclude __pycache__ ./ "$HOST:$stage/"
"${SSH[@]}" "$HOST" bash -s -- "$stage" "$health" "${RELEASE_CHECK:-0}" "${QUIZ_FIREWALL_READY:-0}" <<'REMOTE'
set -euo pipefail
stage=$1 health=$2 check=$3 firewall_ready=$4 dest="$HOME/code/quiz-cpes" unit="$HOME/.config/systemd/user/quiz-cpes.service"
test -s "$HOME/.config/quiz-cpes/openrouter-key" || { echo 'Missing ~/.config/quiz-cpes/openrouter-key'; exit 1; }
test -d "$dest/topics" || { echo "Missing $dest/topics: publish reviewed fiches first"; exit 1; }
cd "$stage"
# Fleet's pinned nixpkgs. Referencing /etc/nixos/servers from this user
# would make Nix reject a Git checkout owned by root.
nix shell github:NixOS/nixpkgs/241313f4e8e508cb9b13278c2b0fa25b9ca27163#nodejs_22 --command bash -euc '
  uname -sm; node --version; npm --version
  npm ci --no-audit --no-fund --prefer-offline --fetch-retries=1 --fetch-timeout=20000
  npm run build
'
test -s "$stage/dist/index.html"
[[ "$check" != 1 ]] || exit 0
# A successful health probe does not test the firewall. Refuse to bind the LAN
# socket until the operator has deployed and checked the fleet rule.
[[ "$firewall_ready" == 1 ]] || { echo 'Set QUIZ_FIREWALL_READY=1 after checking the camarade firewall'; exit 1; }
backup=$(mktemp -d "$HOME/code/.quiz-cpes-previous.XXXXXXXX")
cp -p "$unit" "$backup/quiz-cpes.service"
cp -p "$dest/server/app.py" "$backup/app.py"
# Copy to the target filesystem before switching the live directory names.
cp -r "$stage/dist" "$backup/new-dist"
rollback() {
  code=$?
  trap - ERR
  cp -p "$backup/quiz-cpes.service" "$unit"
  cp -p "$backup/app.py" "$dest/server/app.py"
  if [[ -d "$backup/dist" ]]; then
    rm -rf -- "$dest/dist"
    mv "$backup/dist" "$dest/dist"
  fi
  systemctl --user daemon-reload && systemctl --user restart quiz-cpes.service
  exit "$code"
}
trap rollback ERR
mv "$dest/dist" "$backup/dist"
mv "$backup/new-dist" "$dest/dist"
install -m 0644 "$stage/server/app.py" "$dest/server/app.py"
install -m 0644 "$stage/deploy/quiz-cpes.service" "$unit"
systemctl --user daemon-reload
systemctl --user restart quiz-cpes.service
curl --retry 5 --retry-connrefused --retry-delay 1 --max-time 4 --fail --silent --show-error "$health"
echo
printf 'Previous release: %s\n' "$backup"
REMOTE
