#!/usr/bin/env bash
# Install gosom/google-maps-scraper (mapo's default scraping engine) into ./bin/,
# at the version pinned by GOSOM_VERSION in the Dockerfile. The release binary's
# SHA-256 is checked against the release's checksums.txt.
#
# gosom's browser mode downloads the Playwright driver and Chromium on its first
# run (into ~/.cache); fast mode needs no browser.
set -euo pipefail
cd "$(dirname "$0")/.."

version=$(sed -n 's/^ARG GOSOM_VERSION=//p' Dockerfile)
[ -n "$version" ] || { echo "GOSOM_VERSION not found in Dockerfile" >&2; exit 1; }

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) platform=linux-amd64 ;;
  Linux-aarch64 | Linux-arm64) platform=linux-arm64 ;;
  Darwin-x86_64) platform=darwin-amd64 ;;
  Darwin-arm64) platform=darwin-arm64 ;;
  *) echo "No gosom release binary for $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac

asset="google_maps_scraper-${version}-${platform}"
base="https://github.com/gosom/google-maps-scraper/releases/download/v${version}"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

curl -fsSL -o "$tmp/$asset" "$base/$asset"
curl -fsSL -o "$tmp/checksums.txt" "$base/checksums.txt"
expected=$(awk -v f="$asset" '$2 == f {print $1}' "$tmp/checksums.txt")
actual=$(sha256sum "$tmp/$asset" | cut -d' ' -f1)
[ -n "$expected" ] && [ "$expected" = "$actual" ] || { echo "Checksum mismatch for $asset" >&2; exit 1; }

mkdir -p bin
install -m 0755 "$tmp/$asset" bin/google-maps-scraper
echo "Installed gosom v${version} -> bin/google-maps-scraper"
