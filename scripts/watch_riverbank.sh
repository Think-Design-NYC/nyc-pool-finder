#!/usr/bin/env bash
#
# Daily watch on the NYS Parks page for Riverbank's pool. When the pool hours,
# prices or pool-related documents differ from data/riverbank-watch.json, this
# opens a pull request that updates the snapshot and says what changed — GitHub
# then emails the owner. It never touches data/riverbank.json: typing in a new
# timetable is a person's job. Merging the pull request accepts the new
# snapshot as the baseline.
#
# Runs on the primary Mac from the dedicated refresh clone (launchd,
# com.thinkdesign.poolfinder-riverbank-watch — see DEPLOY.md). It was first
# built as a cloud scheduled task, which could not work: the cloud sandbox
# refuses connections to parks.ny.gov.
#
# It never changes the clone it runs from. Everything happens in a throwaway
# git worktree, so the 06:00 data refresh, which shares this clone and insists
# on being on main, can never find it on another branch.
#
#   scripts/watch_riverbank.sh             # check; open or update a PR on a change
#   DRY_RUN=1 scripts/watch_riverbank.sh   # check and report, but push nothing
#
# Needs git, python3 and an authenticated `gh` on PATH.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"
PAGE="https://parks.ny.gov/visit/state-parks/riverbank-state-park-denny-farrell-riverbank-state-park"

echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) checking Riverbank's page ==="

work=""
finish() {
  local code=$?
  [ -n "$work" ] && git worktree remove --force "$work" >/dev/null 2>&1 || true
  [ "$code" -eq 0 ] && return
  echo "ERROR: Riverbank watch failed (exit $code)"
  osascript -e 'display notification "Could not check the NYS Parks page or open the pull request. Log: ~/Library/Logs/poolfinder-riverbank-watch.log" with title "Riverbank watch failed" sound name "Basso"' >/dev/null 2>&1 || true
}
trap finish EXIT

# The 06:00 refresh can be pulling in this clone at the same moment (both fire
# together when the Mac wakes late), so give a locked fetch a second chance.
git fetch -q origin || { sleep 20; git fetch -q origin; }

# An open watch pull request is the baseline to compare against, so the same
# change is reported once, not every morning until it is merged.
open_pr="$(gh pr list --state open --json number,headRefName \
  --jq '[.[] | select(.headRefName | startswith("riverbank-watch/"))][0] | select(. != null) | "\(.number) \(.headRefName)"')"
if [ -n "$open_pr" ]; then
  pr_number="${open_pr%% *}"
  branch="${open_pr#* }"
  base="origin/$branch"
  echo "Open pull request #$pr_number ($branch) is the baseline."
else
  pr_number=""
  branch="riverbank-watch/$(date +%F-%H%M)"
  base="origin/main"
fi

work="$(mktemp -d)/riverbank-watch"
git worktree add -q --detach "$work" "$base"
cd "$work"

set +e
python3 scripts/check_riverbank.py > "$work/.changes"
code=$?
set -e
cat "$work/.changes"
case "$code" in
  0) exit 0 ;;
  1) ;;
  *) exit 1 ;;  # could not read the page: the trap raises the notification
esac

if [ -n "${DRY_RUN:-}" ]; then
  if [ -n "$pr_number" ]; then next="comment on #$pr_number"; else next="open a pull request"; fi
  echo "DRY_RUN: would commit the new snapshot to $branch and $next."
  exit 0
fi

python3 scripts/check_riverbank.py --update >/dev/null
git checkout -q -B "$branch"
git add data/riverbank-watch.json
git commit -q -m "Riverbank watch: NYS Parks page changed"
git push -q -u origin "$branch"

{
  echo "The NYS Parks page for Riverbank's pool no longer matches the snapshot in \`data/riverbank-watch.json\`."
  echo
  echo '```'
  cat "$work/.changes"
  echo '```'
  echo
  echo "Page: $PAGE"
  echo
  echo "**To do:** read the page and any new or changed document above, and update \`data/riverbank.json\` if the pool's timetable, dates or prices have changed (\`templates\` is the regular week, \`periods\` are dated exceptions, \`season\` holds the dates and holidays)."
  echo
  echo "Merging this accepts the new snapshot as the baseline. It does not change the site's timetable."
} > "$work/.body"

if [ -n "$pr_number" ]; then
  gh pr comment "$pr_number" --body-file "$work/.body"
  echo "Commented on pull request #$pr_number."
else
  gh pr create --base main --head "$branch" \
    --title "Riverbank page changed: check the pool hours" --body-file "$work/.body"
fi
