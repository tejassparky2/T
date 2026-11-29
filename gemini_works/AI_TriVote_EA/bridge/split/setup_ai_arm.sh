#!/usr/bin/env bash
# OPTIONAL SPLIT SETUP, part 2 of 2 — run on ARM VPS while MT5 runs on a separate x86 VPS.
# Note: For a Single ARM64 VPS (recommended), use ../setup_oracle_arm.sh instead!
# Usage:
#   bash setup_ai_arm.sh user@X86_VPS_IP
#   bash setup_ai_arm.sh user@X86_VPS_IP --install-clis
set -euo pipefail
TARGET="${1:?usage: bash setup_ai_arm.sh user@x86_vps_ip [--install-clis]}"
INSTALL_CLIS=0
if [ "${2:-}" = "--install-clis" ]; then INSTALL_CLIS=1; fi

[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user (e.g. ubuntu), not root."; exit 1; }
BRIDGE="$(cd "$(dirname "$0")/.." && pwd)"
KEY=~/.ssh/mt5_link

sudo apt-get update
sudo apt-get install -y sshfs python3 curl ca-certificates chrony
sudo systemctl enable --now chrony

if [ "$INSTALL_CLIS" -eq 1 ]; then
  echo "== Optional Node.js 22 + AI CLIs (codex, claude, agy)"
  if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
    sudo apt-get install -y nodejs
  fi
  sudo npm install -g @openai/codex @anthropic-ai/claude-code
  curl -fsSL https://antigravity.google/cli/install.sh | bash || echo "NOTE: agy installer failed; use GEMINI_API_KEY API mode."
fi

echo "== SSH key for link to $TARGET"
mkdir -p ~/.ssh && chmod 700 ~/.ssh
[ -f "$KEY" ] || ssh-keygen -t ed25519 -N "" -f "$KEY" -C "mt5-link" >/dev/null
if ! ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "$TARGET" true 2>/dev/null; then
  echo
  echo "The x86 VPS does not accept this key yet. Run this line on the x86 VPS:"
  echo "  echo '$(cat "$KEY.pub")' >> ~/.ssh/authorized_keys"
  echo "Then re-run:  bash $0 $TARGET"
  exit 1
fi

echo "== Mount $TARGET:~/.mt5 -> ~/.mt5 (auto-reconnect)"
mkdir -p ~/.mt5
U=~/.config/systemd/user; mkdir -p "$U"
cat > "$U/mt5-link.service" <<UNIT
[Unit]
Description=Mount MT5 folder from x86 VPS ($TARGET)
After=network-online.target
[Service]
ExecStartPre=-/bin/fusermount -uz %h/.mt5
ExecStart=/usr/bin/sshfs -f -o reconnect,ServerAliveInterval=15,ServerAliveCountMax=3,IdentityFile=$KEY,StrictHostKeyChecking=accept-new $TARGET:.mt5 %h/.mt5
ExecStop=/bin/fusermount -u %h/.mt5
Restart=always
RestartSec=15
[Install]
WantedBy=default.target
UNIT

cat > "$U/ai-bridge.service" <<UNIT
[Unit]
Description=AI TriVote v3 Neuro-Symbolic Bridge
Requires=mt5-link.service
After=mt5-link.service
[Service]
WorkingDirectory=$BRIDGE
EnvironmentFile=-$BRIDGE/.env
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStartPre=/bin/sleep 5
ExecStart=/usr/bin/python3 $BRIDGE/ai_bridge.py
Restart=always
RestartSec=10
MemoryMax=1G
[Install]
WantedBy=default.target
UNIT

[ -f "$BRIDGE/config.json" ] || cp "$BRIDGE/config.example.json" "$BRIDGE/config.json"
if [ ! -f "$BRIDGE/.env" ]; then
  cat > "$BRIDGE/.env" <<'ENV'
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GEMINI_API_KEY=
TRIVOTE_TELEGRAM_BOT_TOKEN=
TRIVOTE_TELEGRAM_CHAT_ID=
TRIVOTE_WEBHOOK_URL=
ENV
  chmod 600 "$BRIDGE/.env"
fi

sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now mt5-link
sleep 5
ls ~/.mt5/drive_c >/dev/null 2>&1 && echo "Mount OK: MT5 folder visible." || echo "Mount not ready yet (is MT5 installed on x86 VPS?)"

cat <<TXT

=====================================================================
 Next:
 1. Add API keys to $BRIDGE/.env (chmod 600)
 2. cd $BRIDGE && python3 ai_bridge.py --check && python3 ai_bridge.py --test
 3. systemctl --user enable --now ai-bridge
    journalctl --user -u ai-bridge -f
=====================================================================
TXT
