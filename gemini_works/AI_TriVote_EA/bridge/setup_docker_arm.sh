#!/usr/bin/env bash
# AI TriVote v3 — ARM64 (Oracle Ampere A1) OPTION B: MT5 in Docker (Box64 + Wine 10).
# For native Hangover without Docker (recommended for Single ARM VPS), use setup_oracle_arm.sh instead.
# Usage:
#   bash setup_docker_arm.sh                 # Direct Official REST APIs (default)
#   bash setup_docker_arm.sh --install-clis  # also install Node 22 + codex, claude, agy
set -euo pipefail

INSTALL_CLIS=0
for arg in "$@"; do
  case "$arg" in
    --install-clis) INSTALL_CLIS=1 ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

[ "$(uname -m)" = "aarch64" ] || { echo "For ARM64 only. On x86_64 use setup_ubuntu.sh"; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "Run as a normal sudo user (e.g. ubuntu), not root."; exit 1; }
PAGESIZE="$(getconf PAGESIZE)"
if [ "$PAGESIZE" != "4096" ]; then
  echo "ERROR: kernel page size is $PAGESIZE; Box64/Wine needs a 4K-page kernel (Canonical Ubuntu image)."
  exit 1
fi

DIR="$(cd "$(dirname "$0")" && pwd)"
STACK=~/mt5docker

echo "== Docker + Chrony NTP"
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 git curl ca-certificates python3 chrony
sudo systemctl enable --now chrony
sudo usermod -aG docker "$USER"

if [ "$INSTALL_CLIS" -eq 1 ]; then
  echo "== Optional Node.js 22 + AI CLIs (codex, claude, agy)"
  if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
    sudo apt-get install -y nodejs
  fi
  sudo npm install -g @openai/codex @anthropic-ai/claude-code
  curl -fsSL https://antigravity.google/cli/install.sh | bash || echo "NOTE: agy installer failed; use GEMINI_API_KEY API mode."
fi

echo "== Building the MT5 container (first build takes several minutes)"
mkdir -p "$STACK/config"
cp "$DIR/docker-arm/docker-compose.yml" "$STACK/"
if [ -d "$STACK/src/.git" ]; then
  git -C "$STACK/src" pull --ff-only
else
  git clone https://github.com/zidanomar/MetaTrader5-Docker.git "$STACK/src"
fi
if [ ! -f "$STACK/.env" ]; then
  PW="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)"
  printf 'PUID=%s\nPGID=%s\nMT5_WEB_USER=trader\nMT5_WEB_PASSWORD=%s\n' "$(id -u)" "$(id -g)" "$PW" > "$STACK/.env"
  chmod 600 "$STACK/.env"
fi
(cd "$STACK" && sudo docker compose up -d --build)

CFG="$DIR/config.json"
[ -f "$CFG" ] || cp "$DIR/config.example.json" "$CFG"
python3 - "$CFG" "$STACK/config/.wine/drive_c/Program Files/MetaTrader 5/MQL5/Files/AIBridge" <<'PY'
import json, sys
p, d = sys.argv[1], sys.argv[2]
with open(p, encoding="utf-8") as f:
    c = json.load(f)
c["bridge_dir"] = d
with open(p, "w", encoding="utf-8") as f:
    json.dump(c, f, indent=2)
PY

if [ ! -f "$DIR/.env" ]; then
  cat > "$DIR/.env" <<'ENV'
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GEMINI_API_KEY=
TRIVOTE_TELEGRAM_BOT_TOKEN=
TRIVOTE_TELEGRAM_CHAT_ID=
TRIVOTE_WEBHOOK_URL=
ENV
  chmod 600 "$DIR/.env"
fi
chmod +x "$DIR/start_bridge.sh"

U=~/.config/systemd/user
mkdir -p "$U"
cat > "$U/ai-bridge.service" <<UNIT
[Unit]
Description=AI TriVote v3 Neuro-Symbolic Bridge
After=network-online.target
[Service]
WorkingDirectory=$DIR
EnvironmentFile=-$DIR/.env
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/usr/bin/python3 $DIR/ai_bridge.py
Restart=always
RestartSec=10
MemoryMax=1G
[Install]
WantedBy=default.target
UNIT
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload

cat <<TXT

=====================================================================
 MT5 container is starting (localhost-only web desktop on port 3000).
 1. SSH tunnel:  ssh -L 3000:localhost:3000 $USER@YOUR_VPS_IP
    Open http://localhost:3000 (user "trader", password in $STACK/.env)
 2. Copy AI_TriVote_EA.mq5 into:
    $STACK/config/.wine/drive_c/Program Files/MetaTrader 5/MQL5/Experts/
    compile in MetaEditor, attach to ONE chart (InpDryRun=true first).
 3. Fill API keys in $DIR/.env (chmod 600)
 4. cd $DIR && python3 ai_bridge.py --check && python3 ai_bridge.py --test
 5. systemctl --user enable --now ai-bridge
=====================================================================
TXT
