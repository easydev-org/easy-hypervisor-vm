#!/bin/bash
# ghcr-fetch.sh — download a single-file OCI artifact from GHCR with curl + retries (no oras/crane).
#
# Usage: ghcr-fetch.sh <registry/repo> <tag> <outfile>
# Auth: uses $GITHUB_TOKEN if set (needed for private packages / higher rate limits); public packages
#       pull anonymously. Set $GHCR_USER for the token username (defaults to $GITHUB_ACTOR or "token").
set -euo pipefail

REPO_TAG="${1:?usage: ghcr-fetch.sh <ghcr.io/owner/repo> <tag> <outfile>}"
TAG="${2:?tag}"
OUT="${3:?outfile}"

REG="${REPO_TAG%%/*}"
REST="${REPO_TAG#*/}"
ACCEPT="application/vnd.oci.image.manifest.v1+json,application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.v2+json"

TOKEN_URL="https://${REG}/token?service=${REG}&scope=repository:${REST}:pull"
if [ -n "${GITHUB_TOKEN:-}" ]; then
  USER="${GHCR_USER:-${GITHUB_ACTOR:-token}}"
  TOKEN="$(curl -fsSL --retry 6 --retry-all-errors --retry-delay 3 -u "${USER}:${GITHUB_TOKEN}" "$TOKEN_URL" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')"
else
  TOKEN="$(curl -fsSL --retry 6 --retry-all-errors --retry-delay 3 "$TOKEN_URL" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')"
fi
[ -n "$TOKEN" ] || { echo "error: could not obtain a GHCR token for ${REST}" >&2; exit 1; }
AUTH="Authorization: Bearer ${TOKEN}"

MANIFEST="$(curl -fsSL --retry 6 --retry-all-errors --retry-delay 3 -H "$AUTH" -H "Accept: ${ACCEPT}" \
  "https://${REG}/v2/${REST}/manifests/${TAG}")"
DIGEST="$(printf '%s' "$MANIFEST" | python3 -c 'import sys,json; m=json.load(sys.stdin); ls=m.get("layers",[]); print(ls[0]["digest"] if ls else "")' 2>/dev/null)"
[ -n "$DIGEST" ] || { echo "error: no layer digest in manifest for ${REST}:${TAG}" >&2; echo "$MANIFEST" >&2; exit 1; }

mkdir -p "$(dirname "$OUT")"
curl -fSL --retry 8 --retry-all-errors --retry-delay 5 --retry-max-time 1800 \
  -H "$AUTH" "https://${REG}/v2/${REST}/blobs/${DIGEST}" -o "$OUT"

echo "fetched ${REST}:${TAG} -> ${OUT} ($(wc -c < "$OUT") bytes, blob ${DIGEST})"
