#!/usr/bin/env sh
# TRLens: start in sample mode (macOS, Linux, Windows Git Bash). The screen opens the example
# assessments in samples/, labels every result and report "Sample data", and sends nothing to a gateway.
# No gateway or model is needed.
#   sh scripts/start_sample.sh [--port 8090]
exec sh "$(dirname "$0")/start.sh" --sample "$@"
