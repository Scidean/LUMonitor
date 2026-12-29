#!/bin/sh
# Run LUMonitor straight from the source checkout (desktop app if Electron is available,
# otherwise the browser UI). Use --demo to start with a simulated cooler.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHON="${LUMONITOR_PYTHON:-python3}"
DEMO=0
for arg in "$@"; do
  if [ "$arg" = "--demo" ]; then DEMO=1; fi
done
if [ "${LUMONITOR_BROWSER:-0}" != "1" ] && command -v electron >/dev/null 2>&1; then
  exec electron "$ROOT" "$@"
fi
if [ "$DEMO" -eq 1 ]; then
  exec "$PYTHON" "$ROOT/backend/server.py" --open --demo
fi
exec "$PYTHON" "$ROOT/backend/server.py" --open
