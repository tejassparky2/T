#!/usr/bin/env bash
# Runs the bridge and restarts it if it ever stops. Ctrl+C twice to quit.
cd "$(dirname "$0")"
while true; do
  python3 ai_bridge.py
  echo "Bridge stopped - restarting in 10 s"
  sleep 10
done
