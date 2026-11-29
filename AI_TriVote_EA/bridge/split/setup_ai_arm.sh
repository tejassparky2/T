#!/usr/bin/env bash
# SPLIT SETUP, part 2 of 2 - run on the ARM VPS (e.g. Oracle Always Free Ampere A1).
# Installs the AI CLIs + bridge and mounts the x86 VPS's MT5 folder (~/.mt5) here over SSH,
# so the bridge sees the EA's requests as local files.
# Usage:  bash setup_ai_arm.sh ubuntu@X86_VPS_IP      (private IP if both are in the same VCN)
set -euo pipefail
TARGET="${1:?usage: bash setup_ai_arm.sh user@x86_vps_ip}"
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user (e.g. ubuntu), not root."; exit 1; }
BRIDGE="$(cd "$(dirname "$0")/.." && pwd)"
KEY=~/.ssh/mt5_link

sudo apt update
sudo apt install -y sshfs python3 curl ca-certificates

echo "== Node.js 22 + AI CLIs"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt install -y nodejs
fi
sudo npm install -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli

echo "== SSH key for the link to $TARGET"
mkdir -p ~/.ssh && chmod 700 ~/.ssh
[ -f "$KEY" ] || ssh-keygen -t ed25519 -N "" -f "$KEY" -C "mt5-link" >/dev/null
if ! ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "$TARGET" true 2>/dev/null; then
  echo
  echo "The x86 VPS doesn't accept this key yet. On the x86 VPS run this ONE line:"
  echo
  echo "  echo '$(cat "$KEY.pub")' >> ~/.ssh/authorized_keys"
  echo
  echo "Then run this script again:  bash $0 $TARGET"
  exit 1
fi

echo "== Mount $TARGET:~/.mt5  ->  ~/.mt5 (auto-reconnect)"
mkdir -p ~/.mt5
U=~/.config/systemd/user; mkdir -p "$U"
cat > "$U/mt5-link.service" <<UNIT
[Unit]
Description=Mount MT5 folder from the x86 VPS ($TARGET)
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
Description=AI TriVote bridge (Codex / Claude / Gemini CLIs)
Requires=mt5-link.service
After=mt5-link.service
[Service]
WorkingDirectory=$BRIDGE
ExecStartPre=/bin/sleep 5
ExecStart=/usr/bin/python3 ai_bridge.py
Restart=always
RestartSec=10
Environment=PATH=/usr/local/bin:/usr/bin:/bin
[Install]
WantedBy=default.target
UNIT
[ -f "$BRIDGE/config.json" ] || cp "$BRIDGE/config.example.json" "$BRIDGE/config.json"
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now mt5-link
sleep 5
ls ~/.mt5/drive_c >/dev/null 2>&1 && echo "Mount OK: MT5 folder visible." || echo "Mount not ready yet (is MT5 installed on the x86 VPS?)"

cat <<TXT

=====================================================================
 Next:
 1. Log in to the AIs once:
      codex login --device-auth  |  claude  (then /login)  |  gemini  (Sign in with Google)
 2. cd $BRIDGE
      python3 ai_bridge.py --check      (CLIs found + MT5 folder found?)
      python3 ai_bridge.py --test       (all three answer HOLD?)
 3. Start the bridge for good (starts on boot, restarts on errors):
      systemctl --user enable --now ai-bridge
      journalctl --user -u ai-bridge -f        (live log)
=====================================================================
TXT
