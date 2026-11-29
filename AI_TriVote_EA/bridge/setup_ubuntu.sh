#!/usr/bin/env bash
# AI TriVote - Ubuntu VPS setup (tested target: Ubuntu 22.04 / 24.04)
#   1. desktop + remote desktop (MT5 is a Windows GUI app and runs under Wine, it needs a screen)
#   2. Node.js 22 + the three AI CLIs (Codex, Claude Code, Gemini CLI)
#   3. downloads the official MetaQuotes MT5-for-Linux installer (you run it from the desktop)
# Usage:  bash setup_ubuntu.sh            (full)
#         bash setup_ubuntu.sh --no-desktop (skip XFCE/xrdp if you already have a desktop)
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
  echo "Please run this as a normal user with sudo rights, not root (remote desktop logins as root are blocked)."
  echo "  adduser trader && usermod -aG sudo trader && su - trader"
  exit 1
fi

ARCH="$(uname -m)"
if [ "$ARCH" != "x86_64" ]; then
  echo "WARNING: this VPS is $ARCH (ARM), not x86_64."
  echo "MetaTrader 5 is an x86 Windows program: Wine cannot run it on ARM and the official"
  echo "MT5 Linux installer will fail. The AI CLIs and the bridge DO work on ARM."
  echo "Use an x86 (AMD/Intel) VPS for MT5, e.g. an Oracle VM.Standard.E4/E5.Flex shape."
  read -r -p "Continue anyway (installs everything except a working MT5)? [y/N] " ans
  [ "${ans,,}" = "y" ] || exit 1
fi

sudo apt update
sudo apt install -y curl wget ca-certificates python3

if [ "${1:-}" != "--no-desktop" ]; then
  echo "== Installing XFCE desktop + xrdp (connect with Windows 'Remote Desktop Connection' to this VPS)"
  sudo DEBIAN_FRONTEND=noninteractive apt install -y xfce4 xfce4-goodies xrdp dbus-x11
  echo "xfce4-session" > ~/.xsession
  sudo adduser xrdp ssl-cert || true
  sudo systemctl enable --now xrdp
  if command -v ufw >/dev/null && sudo ufw status | grep -q active; then sudo ufw allow 3389/tcp; fi
fi

echo "== Installing Node.js 22"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt install -y nodejs
fi

echo "== Installing Codex CLI, Claude Code, Gemini CLI"
sudo npm install -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli

echo "== Downloading the official MetaTrader 5 Linux installer"
wget -q -O ~/mt5linux.sh https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5linux.sh
chmod +x ~/mt5linux.sh

cp -n "$(dirname "$0")/config.example.json" "$(dirname "$0")/config.json" || true
chmod +x "$(dirname "$0")/start_bridge.sh"

cat <<'TXT'

=====================================================================
 Done. Next steps (see README.md for details):
 1. Connect with Remote Desktop to this VPS, open a terminal and run:
        ~/mt5linux.sh            (installs Wine + MT5, follow the installer)
 2. Log in to the 3 AIs (can be done over SSH):
        codex login --device-auth
        claude                   (then type /login, follow the link, then /exit)
        gemini                   (choose "Sign in with Google", then /quit)
 3. Copy the EA into MT5, compile, attach to a chart.
 4. python3 ai_bridge.py --check   then   python3 ai_bridge.py --test
 5. ./start_bridge.sh   (or install the systemd service, see README)
=====================================================================
TXT
