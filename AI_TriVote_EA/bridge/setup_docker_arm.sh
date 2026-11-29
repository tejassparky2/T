#!/usr/bin/env bash
# AI TriVote - ARM64 (Oracle Ampere A1) setup, OPTION A: MT5 in Docker (Box64 + Wine 10).
# Experimental community route, not supported by MetaQuotes. Test on a demo account first.
set -euo pipefail

[ "$(uname -m)" = "aarch64" ] || { echo "For ARM64 only. On x86_64 use setup_ubuntu.sh"; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "Run as a normal sudo user (e.g. ubuntu), not root."; exit 1; }
PAGESIZE="$(getconf PAGESIZE)"
if [ "$PAGESIZE" != "4096" ]; then
  echo "ERROR: kernel page size is $PAGESIZE; this image needs a 4K-page kernel (use Oracle's Canonical Ubuntu image)."; exit 1
fi

DIR="$(cd "$(dirname "$0")" && pwd)"
STACK=~/mt5docker

echo "== Docker"
sudo apt update
sudo apt install -y docker.io docker-compose-v2 git curl ca-certificates python3
sudo usermod -aG docker "$USER"

echo "== Node.js 22 + AI CLIs"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt install -y nodejs
fi
sudo npm install -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli

echo "== Building the MT5 image (takes a while the first time)"
mkdir -p "$STACK/config"
cp "$DIR/docker-arm/docker-compose.yml" "$STACK/"
if [ -d "$STACK/src/.git" ]; then git -C "$STACK/src" pull --ff-only; else git clone https://github.com/zidanomar/MetaTrader5-Docker.git "$STACK/src"; fi
if [ ! -f "$STACK/.env" ]; then
  PW="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)"
  printf 'PUID=%s\nPGID=%s\nMT5_WEB_USER=trader\nMT5_WEB_PASSWORD=%s\n' "$(id -u)" "$(id -g)" "$PW" > "$STACK/.env"
  chmod 600 "$STACK/.env"
fi
cd "$STACK" && sudo docker compose up -d --build

# point the bridge at the MT5 folder inside ./config
CFG="$DIR/config.json"
[ -f "$CFG" ] || cp "$DIR/config.example.json" "$CFG"
python3 - "$CFG" "$STACK/config/.wine/drive_c/Program Files/MetaTrader 5/MQL5/Files/AIBridge" <<'PY'
import json, sys
p, d = sys.argv[1], sys.argv[2]
c = json.load(open(p)); c["bridge_dir"] = d; json.dump(c, open(p, "w"), indent=2)
PY
chmod +x "$DIR/start_bridge.sh"

cat <<TXT

=====================================================================
 MT5 container is starting (first start installs MT5 inside it: give it a few minutes).

 1. On your PC open an SSH tunnel:   ssh -L 3000:localhost:3000 $USER@YOUR_VPS_IP
    then browse to  http://localhost:3000
    web login: user "trader", password in $STACK/.env
 2. In MT5: log in to your broker. Copy the EA into
    $STACK/config/.wine/drive_c/Program Files/MetaTrader 5/MQL5/Experts/
    compile it in MetaEditor, attach it to a chart.
 3. AI logins:  codex login --device-auth  |  claude (/login)  |  gemini
 4. Bridge:     cd $DIR && python3 ai_bridge.py --check && python3 ai_bridge.py --test && ./start_bridge.sh

 Logs: sudo docker logs -f mt5      Stop: cd $STACK && sudo docker compose down
 If MT5 won't start in Docker, try OPTION B: bash setup_oracle_arm.sh (Hangover)
=====================================================================
TXT
