#!/bin/sh
# Velocity: daily catch-up push (run by the LaunchAgent com.velocity.git-push at 21:00).
# Pushes committed-but-unpushed work on every local branch that tracks origin.
# It NEVER commits, NEVER stages, NEVER force-pushes; uncommitted changes are left alone
# and only reported. Safe to run by hand any time:  sh scripts/git_push_pending.sh
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
echo "[$(date '+%Y-%m-%d %H:%M:%S')] velocity catch-up push in $REPO"
git remote get-url origin >/dev/null 2>&1 || { echo "  no origin remote; nothing to do"; exit 0; }
git fetch --quiet origin || echo "  fetch failed (offline?); trying push anyway"
status=0
for b in $(git for-each-ref --format='%(refname:short)' refs/heads); do
  up=$(git rev-parse --abbrev-ref --symbolic-full-name "$b@{u}" 2>/dev/null) || { echo "  $b: no upstream, skipped"; continue; }
  ahead=$(git rev-list --count "$up..$b" 2>/dev/null || echo 0)
  if [ "$ahead" -gt 0 ]; then
    if git push --quiet origin "$b"; then echo "  $b: pushed $ahead commit(s)"; else echo "  $b: PUSH FAILED (not forced; resolve by hand)"; status=1; fi
  else
    echo "  $b: up to date"
  fi
done
dirty=$(git status --porcelain | wc -l | tr -d ' ')
[ "$dirty" -gt 0 ] && echo "  note: $dirty uncommitted change(s) left untouched (commit them in a session)"
exit $status
