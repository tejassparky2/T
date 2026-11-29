#!/usr/bin/env bash
# AI TriVote v3 — Flagship Single ARM64 VPS Setup (Oracle Cloud Always Free Ampere A1 / Ubuntu 22.04 or 24.04 aarch64)
#
# Runs EVERYTHING cleanly on ONE ARM64 VPS:
#   1. Chrony NTP (<5ms clock accuracy for M1 grading, fix/rollover blackouts, and bridge heartbeat)
#   2. Lightweight headless virtual display (Xvfb + Openbox) + localhost-only VNC (127.0.0.1:5901 via SSH tunnel)
#   3. Hangover (Wine for ARM64 via FEX — https://github.com/AndreRH/hangover) + MetaTrader 5 installer
#   4. TriVote v3 Python Bridge (pure stdlib, Direct Official REST APIs by default, zero pip dependencies)
#   5. Hardened auto-restarting systemd user services (mt5-display, mt5-wm, mt5-vnc, mt5, ai-bridge)
#
# Note: MT5 on ARM64 via Hangover is a community route, NOT officially supported by MetaQuotes.
#       Always validate on a demo account first (EA defaults to InpDryRun=true).
#
# Usage:
#   bash setup_oracle_arm.sh                 # recommended: Direct REST APIs (no Node/CLI bloat)
#   bash setup_oracle_arm.sh --install-clis  # also install Node 22 + codex, claude, and agy (Antigravity CLI)
#   bash setup_oracle_arm.sh --no-vnc        # skip Xvfb/Openbox/x11vnc if you already have a display
set -euo pipefail

INSTALL_CLIS=0
SETUP_VNC=1
for arg in "$@"; do
  case "$arg" in
    --install-clis) INSTALL_CLIS=1 ;;
    --no-vnc|--no-desktop) SETUP_VNC=0 ;;
    -h|--help)
      sed -n '2,20p' "$0"
      exit 0
      ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

if [ "$(uname -m)" != "aarch64" ]; then
  echo "This script is for ARM64 (aarch64) servers. On x86_64 use setup_ubuntu.sh instead."
  exit 1
fi
if [ "$(id -u)" -eq 0 ]; then
  echo "Run as a normal user with sudo rights (e.g. ubuntu), not root:"
  echo "  adduser trader && usermod -aG sudo trader && su - trader"
  exit 1
fi

PAGESIZE="$(getconf PAGESIZE)"
if [ "$PAGESIZE" != "4096" ]; then
  echo "WARNING: kernel page size is $PAGESIZE (not 4096). Hangover/FEX x86 emulation requires a 4K-page kernel."
  echo "Oracle's Canonical Ubuntu images use 4K pages; Oracle Linux images may use 64K."
  read -r -p "Continue anyway? [y/N] " ans
  [ "${ans,,}" = "y" ] || exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
echo "== Single ARM64 VPS Setup | OS: $PRETTY_NAME | arch: aarch64 | page size: $PAGESIZE"

DIR="$(cd "$(dirname "$0")" && pwd)"

echo "== 1/6 Base packages + Chrony NTP (clock accuracy for M1 grading & blackouts)"
sudo apt-get update
sudo apt-get install -y curl wget ca-certificates python3 jq chrony
sudo systemctl enable --now chrony

RAM_MB="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)"
if [ "$RAM_MB" -lt 8192 ] && ! swapon --show | grep -q '/swapfile'; then
  echo "== Adding 4 GB swapfile (detected ${RAM_MB} MB RAM)"
  sudo fallocate -l 4G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-trivote-swap.conf >/dev/null
  sudo sysctl -q -p /etc/sysctl.d/99-trivote-swap.conf
fi

if [ "$SETUP_VNC" -eq 1 ]; then
  echo "== 2/6 Lightweight headless display (Xvfb + Openbox + localhost-only x11vnc)"
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y xvfb openbox x11vnc dbus-x11
  mkdir -p ~/.vnc
  if [ ! -f ~/.vnc/passwd ]; then
    PW="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 12)"
    x11vnc -storepasswd "$PW" ~/.vnc/passwd >/dev/null
    printf '%s\n' "$PW" > ~/.vnc/password.txt
    chmod 600 ~/.vnc/password.txt ~/.vnc/passwd
  fi
else
  echo "== 2/6 Skipping Xvfb/VNC (--no-vnc)"
fi

echo "== 3/6 Hangover (Wine for ARM64) — latest GitHub release"
VER="${VERSION_ID//./}" # e.g. 24.04 -> 2404
REL_JSON="$(curl -fsSL https://api.github.com/repos/AndreRH/hangover/releases/latest)"
TAG="$(echo "$REL_JSON" | jq -r .tag_name)"
URL="$(echo "$REL_JSON" | jq -r --arg v "$VER" \
  '.assets[].browser_download_url | select(test("ubuntu[-_]?" + $v; "i")) | select(test("arm64|aarch64"; "i"))' | head -n1)"
if [ -z "$URL" ]; then
  echo "No prebuilt Hangover package for Ubuntu $VERSION_ID arm64 in $TAG. Available assets:"
  echo "$REL_JSON" | jq -r '.assets[].name'
  echo "Download the matching release manually from https://github.com/AndreRH/hangover/releases and run: sudo apt install ./hangover*.deb"
  exit 1
fi
echo "Using Hangover $TAG: $URL"
rm -rf ~/hangover_pkg && mkdir -p ~/hangover_pkg
(
  cd ~/hangover_pkg
  wget -q --show-progress "$URL"
  for f in *; do
    case "$f" in
      *.tar|*.tar.*|*.tgz) tar xf "$f" ;;
      *.zip) sudo apt-get install -y unzip && unzip -o "$f" ;;
    esac
  done
  mapfile -t DEBS < <(find . -name '*.deb' -print)
  [ "${#DEBS[@]}" -gt 0 ] || { echo "No .deb found inside Hangover archive"; exit 1; }
  sudo apt-get install -y "${DEBS[@]}"
)

echo "== 4/6 Downloading official MT5 installer"
wget -q -O ~/mt5setup.exe https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe

if [ "$INSTALL_CLIS" -eq 1 ]; then
  echo "== 5/6 Installing optional CLI fallback toolchain (Node 22 + codex + claude + agy)"
  if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
    sudo apt-get install -y nodejs
  fi
  sudo npm install -g @openai/codex @anthropic-ai/claude-code
  echo "Installing Google Antigravity CLI (agy — replaces personal gemini-cli after June 2026)"
  curl -fsSL https://antigravity.google/cli/install.sh | bash || echo "NOTE: agy installer failed; use direct GEMINI_API_KEY API transport (recommended)."
else
  echo "== 5/6 Skipping Node/AI CLIs (v3 defaults to Direct Official REST APIs; re-run with --install-clis if needed)"
fi

echo "== 6/6 Configuring TriVote v3 bridge, .env template, and hardened systemd user services"
cp -n "$DIR/config.example.json" "$DIR/config.json" || true
chmod +x "$DIR/start_bridge.sh" "$DIR/start_mt5_arm.sh" 2>/dev/null || true

if [ ! -f "$DIR/.env" ]; then
  cat > "$DIR/.env" <<'ENV'
# AI TriVote v3 secrets (loaded automatically by ai_bridge.py and systemd ai-bridge.service)
# Fill in your Direct Official API keys (recommended: ~$10-$20/mo total at H1/H4):
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GEMINI_API_KEY=

# Optional Telegram / Discord alerts (enable alerts.enabled=true in config.json):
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
Description=Virtual screen :1 for MetaTrader 5 (ARM64)

[Service]
ExecStart=/usr/bin/Xvfb :1 -screen 0 1600x900x24 -nolisten tcp
Restart=always
RestartSec=5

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
RestartSec=5

[Install]
WantedBy=default.target
UNIT

  cat > "$U/mt5-vnc.service" <<'UNIT'
[Unit]
Description=VNC for MT5 virtual display (localhost ONLY - connect via SSH tunnel)
Requires=mt5-display.service
After=mt5-display.service

[Service]
ExecStartPre=/bin/sleep 2
ExecStart=/usr/bin/x11vnc -display :1 -localhost -rfbport 5901 -forever -shared -rfbauth %h/.vnc/passwd -quiet
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
UNIT
fi

cat > "$U/mt5.service" <<UNIT
[Unit]
Description=MetaTrader 5 under Hangover (ARM64 auto-restart)
After=network-online.target mt5-wm.service
Wants=mt5-display.service mt5-wm.service

[Service]
Environment=DISPLAY=:1
Environment=WINEPREFIX=%h/.mt5
Environment=WINEDEBUG=-all
ExecStartPre=/bin/sleep 5
ExecStart=$DIR/start_mt5_arm.sh
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
UNIT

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

VNC_PW_INFO="(VNC skipped)"
if [ "$SETUP_VNC" -eq 1 ] && [ -f ~/.vnc/password.txt ]; then
  VNC_PW_INFO="$(cat ~/.vnc/password.txt)"
fi

cat <<TXT

================================================================================
 AI TriVote v3 — Single ARM64 VPS Setup Complete!
================================================================================
1. Connect to the localhost-only VNC screen over an SSH tunnel from your PC:
     ssh -L 5901:localhost:5901 $USER@YOUR_VPS_IP
   Open your VNC viewer (RealVNC / TigerVNC) to:  localhost:5901
   VNC password: $VNC_PW_INFO

2. Initialize Hangover Wine prefix & install MetaTrader 5 (from SSH):
     export DISPLAY=:1 WINEPREFIX=~/.mt5
     wineboot -u
     WINEDEBUG=wininet wineboot -u       # Hangover wine-mono download helper
     winecfg -v=win11
     wine ~/mt5setup.exe                 # click through installer in VNC window

3. In MT5 (via VNC):
   - Log in to your DEMO broker account first.
   - Tools -> Options -> Charts -> Max bars in chart = 5000 (keeps ARM RAM low).
   - Copy AI_TriVote_EA.mq5 into MQL5\\Experts\\, compile in MetaEditor, attach to ONE chart.
   - Keep InpDryRun=true and InpSendScreenshots=false (numbers-first) for initial validation!
   - Close MT5 cleanly, then hand it to systemd for 24/7 auto-restart:
       systemctl --user enable --now mt5

4. Add your API keys to:  $DIR/.env   (already chmod 600)
     nano $DIR/.env
   (Or if using --install-clis: set transport="cli" in config.json and run:
     codex login --device-auth  |  claude (/login)  |  agy auth login)

5. Verify & launch the v3 Bridge:
     cd $DIR
     python3 ai_bridge.py --check
     python3 ai_bridge.py --test
     systemctl --user enable --now ai-bridge
     journalctl --user -u ai-bridge -f

   Useful commands:
     python3 ai_bridge.py --scores        # proper dual-stream scoreboard & drift status
     python3 ai_bridge.py --ab-report     # Veto Alpha, null baselines, permutation test
     python3 ai_bridge.py --lab-run       # offline walk-forward Quant Lab (DSR/PBO)
     python3 ai_bridge.py --verify        # SHA-256 tamper-evident ledger check
================================================================================
TXT
