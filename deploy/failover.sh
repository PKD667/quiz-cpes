#!/usr/bin/env bash
# Temporary, reversible quiz failover: tnp serves on loopback; indus forwards
# only nginx's connections for the quiz. DNS and the live NixOS configs do not
# change. Run from the repo root after `npm ci && npm run build`.
set -euo pipefail
mode=${1:-start}
case "$mode" in start|reuse|stop) ;; *) echo 'usage: deploy/failover.sh [start|reuse|stop]' >&2; exit 2 ;; esac
edge=(ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=20 -o ServerAliveCountMax=4
      "${QUIZ_FAILOVER_EDGE:-root@unsuspicious.org}")
# The indus term-lan address was the reachable SSH source during the outage.
# Override it if the primary indus LAN interface is working again.
source_ip=${QUIZ_FAILOVER_SSH_SOURCE:-192.168.1.175}

if [[ "$mode" != stop ]]; then
  test -s dist/index.html
  app_hash=$(shasum -a 256 server/app.py | cut -d' ' -f1)
  index_hash=$(shasum -a 256 dist/index.html | cut -d' ' -f1)
fi
if [[ "$mode" == start ]]; then
  # Transfer only the app release, never topics, credentials or student state.
  tar -cf - server/app.py dist | "${edge[@]}" \
    "ssh -b $(printf %q "$source_ip") -o BatchMode=yes -o ConnectTimeout=12 root@192.168.1.103 'set -eu; if systemctl is-active --quiet quiz-cpes-failover.service; then exit 1; fi; install -d /var/lib/quiz-cpes-failover-release; tar -xf - -C /var/lib/quiz-cpes-failover-release'"
fi

"${edge[@]}" bash -s -- "$mode" "$source_ip" "${app_hash:-none}" "${index_hash:-none}" <<'EDGE'
set -euo pipefail
mode=$1 source_ip=$2 app_hash=$3 index_hash=$4
[[ $(hostname) == indus ]]
tnp=192.168.1.103
spare=(ssh -b "$source_ip" -o BatchMode=yes -o ConnectTimeout=12 "root@$tnp")
rule=(-p tcp -d 192.168.1.154 --dport 8787 -m owner --uid-owner nginx -j REDIRECT --to-ports 18787)
remove_rule() {
  if iptables -w -t nat -C OUTPUT "${rule[@]}" 2>/dev/null; then
    iptables -w -t nat -D OUTPUT "${rule[@]}"
  fi
}
cleanup() {
  remove_rule
  systemctl stop quiz-cpes-failover-tunnel.service 2>/dev/null || true
  "${spare[@]}" 'systemctl stop quiz-cpes-failover.service 2>/dev/null || true' || true
}
if [[ "$mode" == stop ]]; then cleanup; exit; fi

# If camarade recovered meanwhile, leave nginx pointing at it.
if curl -fsS -m 5 http://192.168.1.154:8787/quiz/health >/dev/null 2>&1; then
  echo 'Primary quiz backend is healthy; use the normal installer.' >&2
  exit 1
fi
if iptables -w -t nat -C OUTPUT "${rule[@]}" 2>/dev/null || systemctl is-active --quiet quiz-cpes-failover-tunnel.service; then
  echo 'Quiz failover already exists; refusing to replace it.' >&2
  exit 1
fi
trap cleanup ERR
"${spare[@]}" bash -s -- "$app_hash" "$index_hash" <<'TNP'
set -euo pipefail
[[ $(hostname) == tnp ]]
release=/var/lib/quiz-cpes-failover-release
printf '%s  %s\n' "$1" "$release/server/app.py" "$2" "$release/dist/index.html" | sha256sum -c
key=/home/pkd/.config/quiz-cpes/openrouter-key
[[ $(stat -c '%a' "$key") == 600 ]]
test -s "$release/dist/index.html"
test -d /home/pkd/code/quiz-cpes/topics
curl -fsS -m 5 http://192.168.1.103:8093/health; echo
# systemd already pins the Python environment used by the local scorer.
python=$(systemctl show usi-decide -p ExecStart --value | sed -E 's/.*path=([^ ]*).*/\1/')
test -x "$python"
systemd-run --collect --unit=quiz-cpes-failover \
  -p User=pkd -p StateDirectory=quiz-cpes-failover -p MemoryMax=400M -p NoNewPrivileges=yes \
  -p Restart=on-failure -p RestartSec=3s -p "LoadCredential=openrouter-key:$key" \
  --setenv=HOST=127.0.0.1 --setenv=PORT=18787 \
  --setenv=QUIZ_TOPICS=/home/pkd/code/quiz-cpes/topics --setenv="QUIZ_STATIC=$release/dist" \
  --setenv=QUIZ_DB=/var/lib/quiz-cpes-failover/quiz.sqlite \
  --setenv=QUIZ_AI_URL=http://192.168.1.103:8091 --setenv=QUIZ_MODEL=baguettotron \
  --setenv=QUIZ_OPENROUTER_MODELS=nvidia/nemotron-3.5-super-vl:free,openrouter/free \
  --setenv=QUIZ_DECIDE_URL=http://192.168.1.103:8093 --setenv=QUIZ_TRUST_PROXY=1 \
  "$python" "$release/server/app.py"
curl -fsS --retry 24 --retry-connrefused --retry-delay 2 --retry-max-time 55 -m 5 http://127.0.0.1:18787/quiz/health; echo
TNP
systemd-run --collect --unit=quiz-cpes-failover-tunnel -p Restart=on-failure -p RestartSec=3s \
  /run/current-system/sw/bin/ssh -NT -b "$source_ip" -o BatchMode=yes -o ExitOnForwardFailure=yes \
  -o ConnectTimeout=12 -o ServerAliveInterval=20 -o ServerAliveCountMax=2 \
  -L 127.0.0.1:18787:127.0.0.1:18787 "root@$tnp"
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 -m 5 http://127.0.0.1:18787/quiz/health; echo
iptables -w -t nat -I OUTPUT 1 "${rule[@]}"
curl -fsS -m 10 --resolve unsuspicious.science:443:127.0.0.1 https://unsuspicious.science/quiz/health; echo
trap - ERR
EDGE
