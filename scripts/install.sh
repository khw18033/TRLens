#!/usr/bin/env sh
# TRLens: install (macOS, Linux, Windows Git Bash). Creates web/.venv with the pinned dependencies of
# web/requirements.txt and web/config.json from web/config.example.json when it does not exist.
# Needs Python 3.10 or newer.
#   sh scripts/install.sh [--dev]      (--dev adds the test tools)
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WEB="$ROOT/web"
CHECK="import sys; assert sys.version_info >= (3, 10)"
# Pick a working Python 3.10+: python3 (macOS/Linux), python or py -3 (Windows; python3 there may be the Store stub).
BASE=""
for c in python3 python "py -3"; do
  if $c -c "$CHECK" >/dev/null 2>&1; then BASE="$c"; break; fi
done
[ -n "$BASE" ] || { echo "Python 3.10 or newer is required (python3, python or py -3)."; exit 1; }
$BASE -c "import sys; print('Python', sys.version.split()[0])"
venv_python() {
  if [ -x "$WEB/.venv/bin/python" ]; then echo "$WEB/.venv/bin/python"
  elif [ -x "$WEB/.venv/Scripts/python.exe" ]; then echo "$WEB/.venv/Scripts/python.exe"; fi
}
[ -n "$(venv_python)" ] || $BASE -m venv "$WEB/.venv"
PY=$(venv_python)
REQ=requirements.txt; [ "$1" = "--dev" ] && REQ=requirements-dev.txt
"$PY" -m pip install --disable-pip-version-check -q -r "$WEB/$REQ"
[ -f "$WEB/config.json" ] || { cp "$WEB/config.example.json" "$WEB/config.json"; echo "Created web/config.json (gateway_url, port)."; }
echo "Installed. Start with: sh scripts/start.sh"
