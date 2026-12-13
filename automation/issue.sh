#!/usr/bin/env bash
# Open/update (on failure) or close (on recovery) ONE tracking issue per workflow, so the owner gets
# GitHub's normal issue e-mail. Usage: issue.sh <fail|ok> "<title>" "<body markdown>"
# Needs GH_TOKEN (the workflow's GITHUB_TOKEN with issues: write) and GITHUB_REPOSITORY.
set -uo pipefail
mode="$1"; title="$2"; body="$3"
label="auto-update"
gh label create "$label" --color B60205 --description "Automatic site update problems" -R "$GITHUB_REPOSITORY" >/dev/null 2>&1 || true
num=$(gh issue list -R "$GITHUB_REPOSITORY" --state open --label "$label" --limit 50 --json number,title --jq ".[] | select(.title==\"$title\") | .number" | head -1)
if [ "$mode" = "fail" ]; then
  if [ -n "$num" ]; then gh issue comment "$num" -R "$GITHUB_REPOSITORY" --body "$body"; echo "updated issue #$num"
  else gh issue create -R "$GITHUB_REPOSITORY" --title "$title" --label "$label" --assignee "$GITHUB_REPOSITORY_OWNER" --body "$body" || gh issue create -R "$GITHUB_REPOSITORY" --title "$title" --label "$label" --body "$body"; fi
else
  if [ -n "$num" ]; then gh issue close "$num" -R "$GITHUB_REPOSITORY" --comment "$body"; echo "closed issue #$num"; else echo "nothing to close"; fi
fi
