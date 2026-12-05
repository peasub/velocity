#!/bin/bash
# Velocity: start the iMac's PAPER IB Gateway through IBC, logging in with the paper
# credentials kept in the login Keychain. Installed as ~/velocity-ibc/start_paper_gateway.sh
# and started by the LaunchAgent com.velocity.paper-gateway (docs/runbooks/IMAC_PAPER_GATEWAY.md).
#
# Rules (AGENTS.md, ADR-002 rule 7, ADR-017's paper change of 2026-12-05):
# - never prints, logs or writes the username or password. They live in this process's memory
#   and in the arguments IBC needs (IBC's start script and Java), which this Mac's one user can
#   see in the process list; that user can read the Keychain item anyway;
# - paper only and read-only: refuses unless config.ini is byte for byte the reviewed file
#   (its SHA-256 is pinned below), and passes --mode=paper;
# - fails closed: a missing, empty or swapped Keychain item stops the start;
# - one failed login, then stop: IBC 3.24.2 would log in again after every "Login failed"
#   dialog, so the launcher watches IBC's output, ends it at the first failure and leaves the
#   marker file LOGIN_FAILED; nothing starts again until the operator removes it.
set -euo pipefail
set +x
umask 077

BASE="${VELOCITY_IBC_BASE:-$HOME/velocity-ibc}"
IBC_PATH="$BASE/ibc"
IBC_INI="$BASE/config.ini"
FAILED_MARK="$BASE/LOGIN_FAILED"
GATEWAY_VERSION="10.50"
GATEWAY_PARENT="$HOME/Applications"
SETTINGS_PATH="$HOME/Jts"
SECURITY="${VELOCITY_SECURITY_TOOL:-/usr/bin/security}"
# SHA-256 of ops/imac/ibc_paper_config.ini as reviewed (a test keeps the two equal).
CONFIG_SHA256="6c21852ec1ad4c085cd0eef057495082fa55ddc22254da81a7558b024f3e912a"

stamp() { date -u +%Y-%m-%dT%H:%M:%SZ; }
refuse() { echo "$(stamp) REFUSED: $1" >&2; exit "$2"; }
sha256_of() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
  else sha256sum "$1" | cut -d' ' -f1; fi
}

if /usr/bin/pgrep -f "java.*${IBC_INI}" >/dev/null 2>&1; then
  echo "$(stamp) paper Gateway already running under IBC; nothing to do"
  exit 0
fi

[[ ! -e "$FAILED_MARK" ]] || refuse "an earlier paper login failed ($FAILED_MARK); fix the Keychain items, then delete that file" 5
[[ -f "$IBC_INI" ]] || refuse "no IBC settings at $IBC_INI" 2
[[ "$(sha256_of "$IBC_INI")" == "$CONFIG_SHA256" ]] \
  || refuse "IBC settings differ from the reviewed file (paper, read-only API, no credentials)" 2
[[ -x "$IBC_PATH/scripts/ibcstart.sh" ]] || refuse "IBC is not installed at $IBC_PATH" 2

ib_user="$("$SECURITY" find-generic-password -s velocity-ibkr-paper-user -a velocity -w 2>/dev/null)" \
  || refuse "Keychain item velocity-ibkr-paper-user is missing or the Keychain is locked" 3
ib_pass="$("$SECURITY" find-generic-password -s velocity-ibkr-paper-pass -a velocity -w 2>/dev/null)" \
  || refuse "Keychain item velocity-ibkr-paper-pass is missing or the Keychain is locked" 3
[[ -n "$ib_user" && -n "$ib_pass" ]] || refuse "a paper Keychain item is empty" 3
[[ "$ib_user" != "$ib_pass" ]] || refuse "the two paper Keychain items hold the same value (the username item must hold the username)" 3

echo "$(stamp) starting the paper Gateway $GATEWAY_VERSION through IBC (credentials from the Keychain, not shown)"
rm -f "$BASE"/.ibc-output.*
pipe="$(mktemp -u "$BASE/.ibc-output.XXXXXX")"
mkfifo -m 600 "$pipe"
"$IBC_PATH/scripts/ibcstart.sh" "$GATEWAY_VERSION" --gateway \
  --tws-path="$GATEWAY_PARENT" \
  --tws-settings-path="$SETTINGS_PATH" \
  --ibc-path="$IBC_PATH" \
  --ibc-ini="$IBC_INI" \
  --mode=paper \
  --on2fatimeout=exit \
  --user="$ib_user" \
  --pw="$ib_pass" >"$pipe" 2>&1 &
ibc_pid=$!
unset ib_user ib_pass
trap 'kill -TERM "$ibc_pid" 2>/dev/null || true' TERM INT

status=0
while IFS= read -r line; do
  printf '%s\n' "$line"
  case "$line" in
    *"IBC: Login failed"*|*"oo many failed login"*)
      # ibcstart.sh would start Java again after a cold restart, so it is killed outright,
      # then Java is closed tidily.
      kill -KILL "$ibc_pid" 2>/dev/null || true
      /usr/bin/pkill -TERM -f "java.*${IBC_INI}" 2>/dev/null || true
      echo "$(stamp) paper login failed; IBC stopped so the login is not retried" >"$FAILED_MARK"
      echo "$(stamp) REFUSED: IBKR refused the paper login. IBC is stopped and will not retry. Fix the Keychain items (docs/runbooks/IMAC_PAPER_GATEWAY.md), delete $FAILED_MARK, then start the job again." >&2
      status=4
      break
      ;;
  esac
done <"$pipe"
rm -f "$pipe"
if [[ $status -eq 0 ]]; then
  wait "$ibc_pid" || status=$?
fi
exit "$status"
