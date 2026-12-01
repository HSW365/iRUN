#!/usr/bin/env bash
# Clone the five Solo Stack repos at the versions iRun is tested against.
# Usage: integrations/solo-stack/clone.sh [dest] [owner/repo ...]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; dest="${1:-work/solo-stack}"; shift || true
python3 -c 'import json,sys
for r in json.load(open(sys.argv[1]))["repos"]:
    if not sys.argv[2:] or r["repo"] in sys.argv[2:]: print(r["repo"], r["commit"])' "$here/manifest.json" "$@" |
while read -r repo sha; do
  dir="$dest/${repo#*/}"
  [ -d "$dir/.git" ] || { git init -q "$dir"; git -C "$dir" remote add origin "https://github.com/$repo.git"; }
  git -C "$dir" fetch -q --depth 1 origin "$sha"
  git -C "$dir" checkout -q FETCH_HEAD
  echo "ready $repo@${sha:0:8} -> $dir"
done
