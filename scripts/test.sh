#!/usr/bin/env sh
# TRLens: all automatic tests (macOS, Linux, Windows Git Bash). Needs sh scripts/install.sh --dev, Node 22+
# and Chrome, Chromium or Edge. Runs every step even when one fails, and saves the output of each step and a
# summary in test-results/<date-time>_auto/ (ignored by Git), for review later.
#   sh scripts/test.sh
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT/web" || exit 1
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=.venv/Scripts/python.exe; fi
OUT="$ROOT/test-results/$(date +%Y%m%d-%H%M%S)_auto"
mkdir -p "$OUT"
SUM="$OUT/summary.txt"
{
  echo "TRLens automatic tests"
  echo "date:   $(date '+%Y-%m-%d %H:%M:%S %z')"
  echo "commit: $(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null)$(git -C "$ROOT" diff --quiet 2>/dev/null || echo ' (with uncommitted changes)')"
  echo "python: $("$PY" --version 2>&1)   node: $(node --version 2>&1)"
  echo
} > "$SUM"
FAILED=0
step(){   # step <name> <command...>: runs it, keeps its output in <name>.log, notes the result
  name=$1; shift
  echo "== $name"
  start=$(date +%s)
  "$@" > "$OUT/$name.log" 2>&1; code=$?
  secs=$(( $(date +%s) - start ))
  tail -n 3 "$OUT/$name.log"
  if [ $code -eq 0 ]; then r=PASS; else r="FAIL (exit $code)"; FAILED=$((FAILED + 1)); fi
  printf '%-12s %-16s %4ss  %s\n' "$name" "$r" "$secs" "$(grep -E 'passed|failed|ok$|problems' "$OUT/$name.log" | tail -n 1)" >> "$SUM"
}
export PYTHONDONTWRITEBYTECODE=1
step pytest     "$PY" -m pytest tests -q -p no:cacheprovider
step publicjob  node tests/test_publicjob.mjs
step i18n       node tests/test_i18n.mjs
step e2e        node tests/e2e.mjs
echo >> "$SUM"
if [ $FAILED -eq 0 ]; then echo "RESULT: all steps passed" >> "$SUM"; else echo "RESULT: $FAILED step(s) failed" >> "$SUM"; fi
echo
cat "$SUM"
echo "Saved: $OUT"
[ $FAILED -eq 0 ]
