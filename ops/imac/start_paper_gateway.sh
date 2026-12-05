#!/bin/bash
# Velocity: start the iMac's PAPER IB Gateway through IBC, logging in with the paper
# credentials kept in the login Keychain. Installed as ~/velocity-ibc/start_paper_gateway.sh
# and started by the LaunchAgent com.velocity.paper-gateway (docs/runbooks/IMAC_PAPER_GATEWAY.md).
#
# Rules (AGENTS.md, ADR-002 rule 7):
# - never prints, logs or writes the username or password; they live only in this process's
#   memory and in the arguments IBC needs (visible to this Mac's own user, who can read the
#   Keychain item anyway);
# - paper only: refuses unless config.ini says TradingMode=paper, and passes --mode=paper;
# - fails closed: a missing or empty Keychain item stops the start with a message.
set -euo pipefail
set +x
umask 077

BASE="${VELOCITY_IBC_BASE:-$HOME/velocity-ibc}"
IBC_PATH="$BASE/ibc"
IBC_INI="$BASE/config.ini"
GATEWAY_VERSION="10.50"
GATEWAY_PARENT="$HOME/Applications"
SETTINGS_PATH="$HOME/Jts"
SECURITY="${VELOCITY_SECURITY_TOOL:-/usr/bin/security}"

stamp() { date -u +%Y-%m-%dT%H:%M:%SZ; }
refuse() { echo "$(stamp) REFUSED: $1" >&2; exit "$2"; }

if /usr/bin/pgrep -f "java.*${IBC_INI}" >/dev/null 2>&1; then
  echo "$(stamp) paper Gateway already running under IBC; nothing to do"
  exit 0
fi

[[ -f "$IBC_INI" ]] || refuse "no IBC settings at $IBC_INI" 2
grep -qx 'TradingMode=paper' "$IBC_INI" || refuse "IBC settings are not paper (TradingMode=paper missing)" 2
grep -qx 'ReadOnlyApi=yes' "$IBC_INI" || refuse "IBC settings do not keep the API read-only (ReadOnlyApi=yes missing)" 2
if grep -Eq '^(IbLoginId|IbPassword)=.+' "$IBC_INI"; then
  refuse "IBC settings hold a credential; they must stay empty" 2
fi
[[ -x "$IBC_PATH/scripts/ibcstart.sh" ]] || refuse "IBC is not installed at $IBC_PATH" 2

ib_user="$("$SECURITY" find-generic-password -s velocity-ibkr-paper-user -a velocity -w 2>/dev/null)" \
  || refuse "Keychain item velocity-ibkr-paper-user is missing or the Keychain is locked" 3
ib_pass="$("$SECURITY" find-generic-password -s velocity-ibkr-paper-pass -a velocity -w 2>/dev/null)" \
  || refuse "Keychain item velocity-ibkr-paper-pass is missing or the Keychain is locked" 3
[[ -n "$ib_user" && -n "$ib_pass" ]] || refuse "a paper Keychain item is empty" 3

echo "$(stamp) starting the paper Gateway $GATEWAY_VERSION through IBC (credentials from the Keychain, not shown)"
exec "$IBC_PATH/scripts/ibcstart.sh" "$GATEWAY_VERSION" --gateway \
  --tws-path="$GATEWAY_PARENT" \
  --tws-settings-path="$SETTINGS_PATH" \
  --ibc-path="$IBC_PATH" \
  --ibc-ini="$IBC_INI" \
  --mode=paper \
  --on2fatimeout=exit \
  --user="$ib_user" \
  --pw="$ib_pass"
