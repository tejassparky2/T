#!/usr/bin/env bash
# AI TriVote v3 — x86_64 Ubuntu VPS Setup (Ubuntu 22.04 / 24.04)
#   1. Chrony NTP (<5ms clock sync)
#   2. Lightweight headless virtual display (Xvfb + Openbox + localhost-only x11vnc over SSH tunnel — NO public RDP!)
#   3. Official MetaQuotes MT5-for-Linux installer (~/mt5linux.sh)
#   4. TriVote v3 Python bridge + .env template (Direct Official REST APIs by default; optional --install-clis)
#
# Usage:
#   bash setup_ubuntu.sh                 # recommended: Direct REST APIs + localhost-only VNC
#   bash setup_ubuntu.sh --install-clis  # also install Node 22 + codex, claude, and agy
#   bash setup_ubuntu.sh --no-vnc        # skip Xvfb/Openbox/x11vnc
set -euo pipefail

INSTALL_CLIS=0
SETUP_VNC=1
for arg in "$@"; do
  case "$arg" in
    --install-clis) INSTALL_CLIS=1 ;;
    --no-vnc|--no-desktop) SETUP_VNC=0 ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

if [ "$(id -u)" -eq 0 ]; then
  echo "Please run this as a normal user with sudo rights, not root:"
  echo "  adduser trader && usermod -aG sudo trader && su - trader"
  exit 1
fi

ARCH="$(uname -m)"
if [ "$ARCH" != "x86_64" ]; then
  echo "This VPS is $ARCH (ARM), not x86_64."
  echo "Use the flagship Single ARM64 VPS script instead:  bash setup_oracle_arm.sh"
  exit 1
fi

DIR="$(cd "$(dirname "$0")" && pwd)"

echo "== Base packages + Chrony NTP"
sudo apt-get update
sudo apt-get install -y curl wget ca-certificates python3 chrony
sudo systemctl enable --now chrony

if [ "$SETUP_VNC" -eq 1 ]; then
  echo "== Installing lightweight virtual screen + localhost-only VNC (NEVER exposes port 3389/5901 publicly)"
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y xvfb openbox x11vnc dbus-x11
  mkdir -p ~/.vnc
  if [ ! -f ~/.vnc/passwd ]; then
    PW="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 12)"
    x11vnc -storepasswd "$PW" ~/.vnc/passwd >/dev/null
    printf '%s\n' "$PW" > ~/.vnc/password.txt
    chmod 600 ~/.vnc/password.txt ~/.vnc/passwd
  fi
fi

if [ "$INSTALL_CLIS" -eq 1 ]; then
  echo "== Installing optional CLI fallback toolchain (Node 22 + codex + claude + agy)"
  if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
    sudo apt-get install -y nodejs
  fi
  sudo npm install -g @openai/codex @anthropic-ai/claude-code
  curl -fsSL https://antigravity.google/cli/install.sh | bash || echo "NOTE: agy installer failed; use GEMINI_API_KEY API mode."
fi

echo "== Downloading official MetaTrader 5 Linux installer"
wget -q -O ~/mt5linux.sh https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5linux.sh
chmod +x ~/mt5linux.sh

cp -n "$DIR/config.example.json" "$DIR/config.json" || true
chmod +x "$DIR/start_bridge.sh"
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

U=~/.config/systemd/user
mkdir -p "$U"
if [ "$SETUP_VNC" -eq 1 ]; then
  cat > "$U/mt5-display.service" <<'UNIT'
[Unit]
Description=Virtual screen :1 for MT5
[Service]
ExecStart=/usr/bin/Xvfb :1 -screen 0 1600x900x24 -nolisten tcp
Restart=always
[Install]
WantedBy=default.target
UNIT
  cat > "$U/mt5-wm.service" <<'UNIT'
[Unit]
Description=Openbox window manager on :1
Requires=mt5-display.service
After=mt5-display.service
[Service]
Environment=DISPLAY=:1
ExecStartPre=/bin/sleep 2
ExecStart=/usr/bin/openbox
Restart=always
[Install]
WantedBy=default.target
UNIT
  cat > "$U/mt5-vnc.service" <<'UNIT'
[Unit]
Description=Localhost-only VNC on :1 (connect via SSH tunnel)
Requires=mt5-display.service
After=mt5-display.service
[Service]
ExecStartPre=/bin/sleep 2
ExecStart=/usr/bin/x11vnc -display :1 -localhost -rfbport 5901 -forever -shared -rfbauth %h/.vnc/passwd -quiet
Restart=always
[Install]
WantedBy=default.target
UNIT
fi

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
if [ "$SETUP_VNC" -eq 1 ]; then
  systemctl --user enable --now mt5-display mt5-wm mt5-vnc
fi

cat <<TXT

=====================================================================
 Done. Next steps (secure localhost-only VNC):
 1. SSH tunnel from your PC:  ssh -L 5901:localhost:5901 $USER@YOUR_VPS_IP
    Connect VNC viewer to localhost:5901 (password in ~/.vnc/password.txt)
 2. Run MT5 installer:  DISPLAY=:1 ~/mt5linux.sh
 3. Add API keys to $DIR/.env (chmod 600)
 4. cd $DIR && python3 ai_bridge.py --check && python3 ai_bridge.py --test
 5. systemctl --user enable --now ai-bridge
=====================================================================
TXT
