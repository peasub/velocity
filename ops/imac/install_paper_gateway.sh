#!/bin/bash
# Velocity: install the iMac's paper Gateway auto-login (IBC + Keychain + LaunchAgent).
# The OPERATOR runs this from the laptop:  sh ~/Documents/velocity/ops/imac/install_paper_gateway.sh
# It reaches the iMac over Velocity's own SSH key (~/.ssh/velocity_imac), never V1's.
# Runbook: docs/runbooks/IMAC_PAPER_GATEWAY.md.
#
# What it does on the iMac, and nothing else:
#   1. puts IBC 3.24.2 (checksum checked) and Velocity's two files in ~/velocity-ibc;
#   2. checks the two Keychain items exist (by name only: it never reads a value);
#   3. installs the LaunchAgent com.velocity.paper-gateway (its own label);
#   4. closes an IB Gateway 10.50 window that was opened by hand (IBC starts its own), but
#      stops instead if anything listens on the live port 4001;
#   5. starts the job and waits up to 3 minutes for the paper API port 4002 and IBC's
#      "Read-Only API checkbox is ... set to: true" line.
# It never touches V1's files, jobs or port 8501, and never places, changes or cancels an order.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HOST="${VELOCITY_IMAC:-spl@SPLs-iMac.local}"
KEY="$HOME/.ssh/velocity_imac"
ZIP_URL="https://github.com/IbcAlpha/IBC/releases/download/3.24.2/IBCMacos-3.24.2.zip"
ZIP_SHA="2449ef36d758ea56c6ca15fc6b6c4cbe626c8f0a95e36f6455c717ee390add93"
SSH_OPTS=(-i "$KEY" -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=8)

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "1/5 downloading IBC 3.24.2 and checking its checksum"
curl -fsSL -o "$tmp/IBC.zip" "$ZIP_URL"
echo "$ZIP_SHA  $tmp/IBC.zip" | shasum -a 256 -c -

echo "2/5 copying to the iMac (~/velocity-ibc)"
ssh "${SSH_OPTS[@]}" "$HOST" 'mkdir -p ~/velocity-ibc/ibc ~/velocity-ibc/logs && chmod 700 ~/velocity-ibc'
scp -q "${SSH_OPTS[@]}" "$tmp/IBC.zip" "$HERE/ibc_paper_config.ini" "$HERE/start_paper_gateway.sh" \
  "$HERE/com.velocity.paper-gateway.plist" "$HOST":velocity-ibc/

echo "3/5 installing on the iMac"
ssh "${SSH_OPTS[@]}" "$HOST" "ZIP_SHA=$ZIP_SHA bash -s" <<'REMOTE'
set -euo pipefail
cd ~/velocity-ibc
echo "$ZIP_SHA  IBC.zip" | shasum -a 256 -c -
unzip -q -o IBC.zip -d ibc && rm IBC.zip
chmod +x ibc/*.sh ibc/scripts/*.sh
mv ibc_paper_config.ini config.ini && chmod 600 config.ini && chmod 700 start_paper_gateway.sh
for s in velocity-ibkr-paper-user velocity-ibkr-paper-pass; do
  security find-generic-password -s "$s" -a velocity >/dev/null 2>&1 \
    || { echo "STOP: Keychain item $s is missing (see the runbook)"; exit 3; }
done
mkdir -p ~/Library/LaunchAgents
sed "s#__HOME__#$HOME#g" com.velocity.paper-gateway.plist > ~/Library/LaunchAgents/com.velocity.paper-gateway.plist
rm com.velocity.paper-gateway.plist
plutil -lint ~/Library/LaunchAgents/com.velocity.paper-gateway.plist

if [ -e ~/velocity-ibc/LOGIN_FAILED ]; then
  echo "STOP: an earlier paper login failed (~/velocity-ibc/LOGIN_FAILED). Fix the Keychain items, delete that file, then run this again."
  exit 5
fi

echo "4/5 closing a Gateway window opened by hand, if any"
if nc -z -G 2 127.0.0.1 4001 2>/dev/null; then
  echo "STOP: something listens on the live port 4001. Close the live Gateway by hand first; this installer never closes it."
  exit 6
fi
pkill -TERM -f "IB Gateway 10.50.app/Contents/MacOS/JavaApplicationStub" || true
sleep 5

echo "5/5 starting the job and waiting for the paper API (up to 3 minutes)"
LOG=~/velocity-ibc/logs/paper-gateway.log
launchctl bootout "gui/$(id -u)/com.velocity.paper-gateway" 2>/dev/null || true
sleep 3
seen=$(wc -l < "$LOG" 2>/dev/null || echo 0)   # judge only what this start writes
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.velocity.paper-gateway.plist
for _ in $(seq 1 36); do
  if [ -e ~/velocity-ibc/LOGIN_FAILED ]; then
    echo "FAIL: IBKR refused the paper login; IBC stopped without retrying. Check the Keychain items (runbook), delete ~/velocity-ibc/LOGIN_FAILED, run this again."
    exit 4
  fi
  if nc -z -G 2 127.0.0.1 4002 2>/dev/null \
     && tail -n +"$((seen + 1))" "$LOG" | grep -aE "Read-Only API checkbox is (already|now) set to: true" >/dev/null; then
    echo "PASS: the paper Gateway is logged in, its API listens on port 4002 and is read-only"
    exit 0
  fi
  sleep 5
done
echo "FAIL: no read-only paper API after 3 minutes. Look at the iMac screen, and send Claude the last lines of $LOG"
exit 1
REMOTE
