#!/usr/bin/env bash
# Compare the pinned gosom version (GOSOM_VERSION in the Dockerfile) with the
# latest release of gosom/google-maps-scraper. Exit code 1 if a newer one exists.
#
# To move to a new release: read its notes, set GOSOM_VERSION in the Dockerfile,
# run scripts/install_gosom.sh, then the tests and a small test scrape.
set -euo pipefail
cd "$(dirname "$0")/.."

pinned=$(sed -n 's/^ARG GOSOM_VERSION=//p' Dockerfile)
latest=$(curl -fsSL https://api.github.com/repos/gosom/google-maps-scraper/releases/latest \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"].lstrip("v"))')

if [ "$pinned" = "$latest" ]; then
  echo "gosom is up to date: v${pinned}"
else
  echo "gosom v${latest} is out (pinned: v${pinned})."
  echo "Release notes: https://github.com/gosom/google-maps-scraper/releases/tag/v${latest}"
  exit 1
fi
