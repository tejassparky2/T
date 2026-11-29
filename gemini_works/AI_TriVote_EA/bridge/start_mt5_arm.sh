#!/usr/bin/env bash
# Start MetaTrader 5 under Hangover (Wine for ARM64).
# Safe to run interactively in VNC or headless via systemd (mt5.service).
set -euo pipefail
export WINEPREFIX="${WINEPREFIX:-$HOME/.mt5}"
export DISPLAY="${DISPLAY:-:1}"
export WINEDEBUG="${WINEDEBUG:--all}"

EXE="$WINEPREFIX/drive_c/Program Files/MetaTrader 5/terminal64.exe"
if [ ! -f "$EXE" ]; then
  # Fallback search in case broker installer named folder slightly differently
  EXE="$(find "$WINEPREFIX/drive_c/Program Files" -maxdepth 2 -name terminal64.exe 2>/dev/null | head -n1 || true)"
fi
if [ -z "$EXE" ] || [ ! -f "$EXE" ]; then
  echo "MT5 terminal64.exe not found in $WINEPREFIX. Install it first: DISPLAY=:1 WINEPREFIX=~/.mt5 wine ~/mt5setup.exe" >&2
  exit 1
fi
exec wine "$EXE" "$@"
