#!/bin/sh
# One-time Trello setup for the board sync.
#
# Asks for the Trello API key and token (hidden input in Terminal, or hidden
# pop-up boxes when run without a terminal), checks them against Trello, then
# stores them:
#   - as the GitHub secrets TRELLO_KEY and TRELLO_TOKEN (for the sync Action);
#   - in the macOS Keychain as velocity-trello-key and velocity-trello-token
#     (so local sessions can run --report on a private board).
# Finally it starts the trello-sync workflow. The values are passed only through
# stdin and the environment of this script's child processes; they are never
# printed or written to a file.
#
# Use the classic API key and token: Power-Up admin -> your Power-Up -> "API key"
# tab -> Generate, then the "Token" link next to the key. Not the OAuth 2.0
# page: Atlassian says API tokens remain the right choice for bots and
# unattended automations.
set -eu

REPO=peasub/velocity
trap '[ -t 0 ] && stty echo 2>/dev/null || true' EXIT
trap '[ -t 0 ] && stty echo 2>/dev/null; exit 130' INT TERM
ROOT=$(cd "$(dirname "$0")/.." && pwd)

ask() {
    if [ -t 0 ]; then
        printf '%s: ' "$1" >&2
        stty -echo
        IFS= read -r value || value=""
        stty echo
        printf '\n' >&2
        printf '%s' "$value"
    else
        osascript -e "text returned of (display dialog \"$1\" default answer \"\" with hidden answer with title \"Velocity: Trello setup\" giving up after 600)"
    fi
}

# The API key may come from TRELLO_KEY; it identifies the app and is not the secret part.
KEY=${TRELLO_KEY:-}
if [ -z "$KEY" ]; then
    KEY=$(ask "Paste your Trello API key") || { echo "Cancelled; nothing saved." >&2; exit 1; }
fi
KEY=$(printf '%s' "$KEY" | tr -d '[:space:]')
case "$KEY" in
    "" | *[!0-9a-fA-F]*)
        echo "That key doesn't look like a Trello API key (32 letters and digits, 0-9 and a-f)." >&2
        echo "Use the 'API key' tab, not the OAuth 2.0 Client ID. Nothing saved." >&2
        exit 1 ;;
esac
if [ "${#KEY}" -ne 32 ]; then
    echo "The API key should be 32 characters; got ${#KEY}. Nothing saved." >&2
    exit 1
fi
if [ "${OPEN_AUTHORIZE:-0}" = 1 ]; then
    open "https://trello.com/1/authorize?expiration=never&name=Velocity%20sync&scope=read,write&response_type=token&key=$KEY"
fi

# Prints nothing on success; on failure prints the reason (never the values).
check_token() {
    TRELLO_KEY="$KEY" TRELLO_TOKEN="$TOKEN" python3 - "$ROOT/scripts" <<'EOF'
import os
import sys

sys.path.insert(0, sys.argv[1])
import trello_sync as ts

client = ts.TrelloClient(os.environ["TRELLO_KEY"], os.environ["TRELLO_TOKEN"])
try:
    me = client.get("/members/me", fields="username")
    board = client.get(f"/boards/{ts.BOARD_ID}", fields="name")
except ts.TrelloError as exc:
    sys.exit(f"Trello rejected the token ({exc}).")
print(f"Trello accepted the token: user @{me['username']}, board '{board['name']}'.")
EOF
}

PROMPT="Paste your Trello token: the long code starting with ATTA that Trello shows after you click Allow. (Not the Secret from the API key page.)"
attempt=1
while :; do
    TOKEN=$(ask "$PROMPT") || { echo "Cancelled; nothing saved." >&2; exit 1; }
    TOKEN=$(printf '%s' "$TOKEN" | tr -d '[:space:]')
    case "$TOKEN" in
        "" | *[!0-9A-Za-z]*) echo "Attempt $attempt: that is not a Trello token (letters and digits only)." >&2 ;;
        *) if check_token; then break; fi ;;
    esac
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 3 ]; then
        echo "Three tries failed. Nothing saved." >&2
        exit 1
    fi
    PROMPT="Trello rejected that token (try $attempt of 3). Paste the code starting with ATTA shown after you click Allow, not the Secret."
done

printf '%s' "$KEY" | gh secret set TRELLO_KEY -R "$REPO"
printf '%s' "$TOKEN" | gh secret set TRELLO_TOKEN -R "$REPO"
printf 'add-generic-password -U -a %s -s velocity-trello-key -w %s\nadd-generic-password -U -a %s -s velocity-trello-token -w %s\n' \
    "$USER" "$KEY" "$USER" "$TOKEN" | security -i >/dev/null
echo "Saved to GitHub secrets and the macOS Keychain."

gh workflow run trello-sync.yml -R "$REPO" --ref main
echo "Started the board sync; the board fills in about two minutes."
