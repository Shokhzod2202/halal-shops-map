#!/usr/bin/env bash
# Ask GitHub Pages to build the given commit and wait until it is live (legacy branch build).
# Pushes made with the workflow token do not always start a Pages build on their own, so we request one.
set -uo pipefail
sha="$1"; repo="$GITHUB_REPOSITORY"
gh api -X POST "repos/$repo/pages/builds" >/dev/null 2>&1 || echo "::warning::could not request a Pages build (it may start by itself)"
for i in $(seq 1 60); do
  sleep 15
  line=$(gh api "repos/$repo/pages/builds/latest" --jq '.status + " " + .commit' 2>/dev/null || echo "unknown x")
  st=$(echo "$line" | cut -d' ' -f1); commit=$(echo "$line" | cut -d' ' -f2)
  echo "pages build: $st $(echo "$commit" | cut -c1-7)"
  if [ "$st" = "built" ] && [ "$commit" = "$sha" ]; then echo "Pages build done for $sha"; exit 0; fi
  if [ "$st" = "errored" ] && [ "$commit" = "$sha" ]; then echo "::error::Pages build errored"; exit 1; fi
  if [ $((i % 12)) = 0 ]; then gh api -X POST "repos/$repo/pages/builds" >/dev/null 2>&1 || true; fi
done
echo "::warning::Pages build not confirmed after 15 minutes"; exit 0
