#!/usr/bin/env bash
# Start MT5 installed with setup_oracle_arm.sh (Hangover). Run inside the Remote Desktop session.
export WINEPREFIX="$HOME/.mt5"
EXE="$WINEPREFIX/drive_c/Program Files/MetaTrader 5/terminal64.exe"
[ -f "$EXE" ] || { echo "MT5 not installed yet: wine ~/mt5setup.exe"; exit 1; }
exec wine "$EXE" "$@"
