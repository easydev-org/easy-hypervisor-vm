#!/bin/bash
# fetch-ehyp.sh — download the `ehyp-x86_64-linux-static` artifact built by easydev-org/easy-hypervisor
# CI and print the path to the binary.
#
# Usage: fetch-ehyp.sh <outdir>
# Env:   GH_TOKEN or GITHUB_TOKEN (actions:read on easydev-org/easy-hypervisor)
#        EHYP_REF    branch to pick the newest artifact from (default: main)
#        EHYP_ARTIFACT_ID  exact artifact id (skips the lookup)
set -euo pipefail

OUTDIR="${1:?usage: fetch-ehyp.sh <outdir>}"
REPO="${EHYP_REPO:-easydev-org/easy-hypervisor}"
REF="${EHYP_REF:-main}"
TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
[ -n "$TOKEN" ] || { echo "error: set GH_TOKEN/GITHUB_TOKEN" >&2; exit 1; }

mkdir -p "$OUTDIR"
ART_URL=""

if [ -n "${EHYP_ARTIFACT_ID:-}" ]; then
  ART_ID="$EHYP_ARTIFACT_ID"
else
  # Newest non-expired artifact whose workflow run is on the requested branch.
  ART_ID="$(curl -fsSL --retry 4 -H "Authorization: Bearer $TOKEN" \
    "https://api.github.com/repos/${REPO}/actions/artifacts?per_page=100" \
    | REF="$REF" python3 -c '
import json, os, sys
ref = os.environ["REF"]
items = [a for a in json.load(sys.stdin).get("artifacts", [])
         if not a.get("expired") and a.get("name", "").startswith("ehyp-")
         and a.get("workflow_run", {}).get("head_branch") == ref]
items.sort(key=lambda a: a.get("created_at", ""), reverse=True)
print(items[0]["id"] if items else "")
')"
fi
[ -n "$ART_ID" ] || { echo "error: no ehyp artifact found for ref ${REF}" >&2; exit 1; }

echo "downloading artifact ${ART_ID} (${REPO}@${REF})..." >&2
curl -fSL --retry 6 --retry-all-errors -H "Authorization: Bearer $TOKEN" \
  "https://api.github.com/repos/${REPO}/actions/artifacts/${ART_ID}/zip" -o "$OUTDIR/ehyp.zip"
rm -rf "$OUTDIR/x" && mkdir -p "$OUTDIR/x"
unzip -oq "$OUTDIR/ehyp.zip" -d "$OUTDIR/x"
BIN="$(find "$OUTDIR/x" -type f -name ehyp | head -1)"
[ -n "$BIN" ] || { echo "error: artifact ${ART_ID} has no ehyp file" >&2; exit 1; }
chmod +x "$BIN"
cp "$BIN" "$OUTDIR/ehyp"
echo "$OUTDIR/ehyp"
