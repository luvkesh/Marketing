#!/usr/bin/env bash
# What a machine of the Videos workflow needs besides the app: Chromium, the fonts for Hindi
# and CJK text, and the packages named as arguments. A download can hang without an end (one
# held a run, and every run behind it, for hours on 2026-12-22), so each step has a time
# limit and three tries. The package mirror can also be slow without hanging (36 MB in seven
# minutes, the same evening): apt keeps what it has downloaded, so a new try goes on from there.
#
#   tools/video/install-tools.sh ffmpeg
set -euo pipefail
cd "$(dirname "$0")/../../apps/web"
playwright=node_modules/.bin/playwright

patiently() {
  for try in 1 2 3; do
    "$@" && return
    echo "Try $try of 3 did not finish: $*" >&2
    sleep "${PAUSE:-5}"
  done
  return 1
}
# The limit runs as root too: a user's own `timeout` may not stop a command of root's.
as_root() { sudo env "PATH=$PATH" DEBIAN_FRONTEND=noninteractive timeout --kill-after=10 "$@"; }
# A try that was stopped half-way can leave packages unpacked and not set up.
packages() { as_root 120 dpkg --configure -a && as_root 120 apt-get update -q && as_root 900 "$@"; }

patiently timeout --kill-after=10 300 "$playwright" install chromium
patiently packages "$playwright" install-deps chromium
patiently packages apt-get install -y -q fonts-noto-core fonts-noto-cjk "$@"
