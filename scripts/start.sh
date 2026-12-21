#!/usr/bin/env sh
# TRLens: start (macOS, Linux, Windows Git Bash). Serves the screen on http://127.0.0.1:<port>/ (loopback only).
#   sh scripts/start.sh [--port 8090] [--fake-gateway] [--sample]
# --fake-gateway: development without a real gateway (web/tests/fake_gateway.py on 127.0.0.1:18080,
# no sign-in, sample jobs).
# --sample: sample mode (same as sh scripts/start_sample.sh): the screen opens the sample jobs,
# labelled Sample data, and sends nothing to the gateway. No gateway or
# model is needed.
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WEB="$ROOT/web"
if [ -x "$WEB/.venv/bin/python" ]; then PY="$WEB/.venv/bin/python"
elif [ -x "$WEB/.venv/Scripts/python.exe" ]; then PY="$WEB/.venv/Scripts/python.exe"
else echo "Run sh scripts/install.sh first."; exit 1; fi
PORT=""; FAKE=""; SAMPLE=""
while [ $# -gt 0 ]; do case "$1" in --port) PORT="$2"; shift 2;; --fake-gateway) FAKE=1; shift;; --sample) SAMPLE=1; shift;; *) shift;; esac; done
# The path goes in as an argument so Git Bash converts it for Windows Python.
[ -n "$PORT" ] || PORT=$("$PY" -c "import json,pathlib,sys; p=pathlib.Path(sys.argv[1]); print(json.loads(p.read_text(encoding='utf-8-sig')).get('port', 8090) if p.is_file() else 8090)" "$WEB/config.json" | tr -d '\r')
if [ -n "$SAMPLE" ]; then
  export TRLENS_SAMPLES=1
  echo "SAMPLE MODE: sample jobs, labelled Sample data; nothing is sent to the gateway."
else
  export TRLENS_SAMPLES=0
fi
if [ -n "$FAKE" ]; then
  "$PY" "$WEB/tests/fake_gateway.py" --port 18080 --open & FG=$!
  trap 'kill $FG 2>/dev/null' EXIT INT TERM
  export TRLENS_GATEWAY_URL=http://127.0.0.1:18080
  echo "Fake gateway (development only): http://127.0.0.1:18080"
fi
echo "TRLens: http://127.0.0.1:$PORT/   (Ctrl+C to stop)"
cd "$WEB" && "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
