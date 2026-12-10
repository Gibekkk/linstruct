#!/usr/bin/env bash
# Run Linstruct from this folder (uses the bundled .deps/ if present).
here="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$here/.deps" ]; then export PYTHONPATH="$here/.deps${PYTHONPATH:+:$PYTHONPATH}"; fi
export PYTHONPATH="$here${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m linstruct "$@"
