#!/bin/bash
# smoke.sh — run one OS from os/<name>.toml: fetch its raw disk from GHCR, render the ehyp config,
# boot with the easy-hypervisor binary and assert the smoke action.
#
# Usage: smoke.sh <name> [name...]
#        smoke.sh --all
# Env:   EHYP_BIN   path to the ehyp binary (required; scripts/fetch-ehyp.sh downloads the CI artifact)
#        WORK       scratch dir (default: mktemp -d /tmp/ehv-smoke.XXXXXX)
#        KEEP_WORK  set to keep the scratch dir
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EHYP="${EHYP_BIN:-}"
[ -x "$EHYP" ] || { echo "::error::EHYP_BIN is not an executable: '${EHYP}'" >&2; exit 2; }
WORK="${WORK:-$(mktemp -d /tmp/ehv-smoke.XXXXXX)}"
mkdir -p "$WORK"
export GITHUB_TOKEN="${GITHUB_TOKEN:-${GH_TOKEN:-}}"

if [ "${1:-}" = "--all" ]; then
  NAMES="$(ls "$ROOT"/os/*.toml | xargs -n1 basename | sed 's/\.toml$//')"
else
  NAMES="$*"
fi
[ -n "$NAMES" ] || { echo "usage: smoke.sh <name>... | --all" >&2; exit 2; }

RC=0
for name in $NAMES; do
  echo "================================================================"
  echo "=== OS: $name  ($(date -u +%T))"
  python3 "$ROOT/scripts/run_one.py" "$ROOT/os/$name.toml" "$EHYP" "$WORK" || RC=1
done
if [ -z "${KEEP_WORK:-}" ] && [ -z "${WORK_SET:-}" ]; then
  :
fi
[ "$RC" = 0 ] && echo "ALL OK" || echo "SOME FAILED"
exit "$RC"
