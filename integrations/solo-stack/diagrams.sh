#!/usr/bin/env bash
# Render every content/diagrams/<name>.<type>.json into assets/diagrams/<name>.html with Archify.
set -euo pipefail
cd "$(dirname "$0")/../.."
integrations/solo-stack/clone.sh work/solo-stack tt-a1i/archify
list=()
for spec in content/diagrams/*.json; do
  base="$(basename "$spec" .json)"; type="${base##*.}"; name="${base%.*}"
  node work/solo-stack/archify/archify/bin/archify.mjs render "$type" "$spec" "assets/diagrams/$name.html"
  list+=("$name")
done
python3 -c 'import json,sys; json.dump(sys.argv[1:], open("assets/diagrams/index.json","w"))' "${list[@]}"
