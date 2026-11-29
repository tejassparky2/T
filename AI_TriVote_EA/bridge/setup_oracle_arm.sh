#!/usr/bin/env bash
# AI TriVote - EXPERIMENTAL setup for ARM64 servers (Oracle Cloud Always Free Ampere A1)
#
# MT5 is an x86-64 Windows program. On ARM it runs through Hangover
# (https://github.com/AndreRH/hangover): Wine for ARM64 that emulates only the
# Windows app (FEX emulator), everything else runs natively.
# This is a community route, NOT supported by MetaQuotes. Test on a demo account first.
#
# Usage:  bash setup_oracle_arm.sh             (full)
#         bash setup_oracle_arm.sh --no-desktop
set -euo pipefail

if [ "$(uname -m)" != "aarch64" ]; then
  echo "This script is for ARM64 servers. On x86_64 use setup_ubuntu.sh instead."; exit 1
fi
if [ "$(id -u)" -eq 0 ]; then
  echo "Run as a normal user with sudo rights, not root:"
  echo "  adduser trader && usermod -aG sudo trader && su - trader"; exit 1
fi
PAGESIZE="$(getconf PAGESIZE)"
if [ "$PAGESIZE" != "4096" ]; then
  echo "WARNING: kernel page size is $PAGESIZE (not 4096). x86 emulation usually needs a 4K-page kernel."
  echo "Oracle's Ubuntu images use 4K pages; Oracle Linux images may not. Use the Canonical Ubuntu image."
  read -r -p "Continue anyway? [y/N] " a; [ "${a,,}" = "y" ] || exit 1
fi

. /etc/os-release
echo "OS: $PRETTY_NAME  arch: aarch64  page size: $PAGESIZE"

sudo apt update
sudo apt install -y curl wget ca-certificates python3 jq

if [ "${1:-}" != "--no-desktop" ]; then
  echo "== XFCE desktop + xrdp"
  sudo DEBIAN_FRONTEND=noninteractive apt install -y xfce4 xfce4-goodies xrdp dbus-x11
  echo "xfce4-session" > ~/.xsession
  sudo adduser xrdp ssl-cert || true
  sudo systemctl enable --now xrdp
fi

echo "== Hangover (Wine for ARM64) - latest release"
VER="${VERSION_ID//./}"                       # 24.04 -> 2404
REL_JSON="$(curl -fsSL https://api.github.com/repos/AndreRH/hangover/releases/latest)"
TAG="$(echo "$REL_JSON" | jq -r .tag_name)"
URL="$(echo "$REL_JSON" | jq -r --arg v "$VER" \
  '.assets[].browser_download_url | select(test("ubuntu[-_]?" + $v; "i")) | select(test("arm64|aarch64"; "i"))' | head -n1)"
if [ -z "$URL" ]; then
  echo "No Hangover package for Ubuntu $VERSION_ID arm64 in $TAG. Available files:"
  echo "$REL_JSON" | jq -r '.assets[].name'
  echo "Download the right one from https://github.com/AndreRH/hangover/releases and run: sudo apt install ./hangover*.deb"
  exit 1
fi
echo "Using $TAG: $URL"
rm -rf ~/hangover_pkg && mkdir -p ~/hangover_pkg && cd ~/hangover_pkg
wget -q --show-progress "$URL"
for f in *; do
  case "$f" in
    *.tar|*.tar.*|*.tgz) tar xf "$f" ;;
    *.zip) sudo apt install -y unzip && unzip -o "$f" ;;
  esac
done
DEBS="$(find . -name '*.deb' | sed 's|^|./|;s|^\./\./|./|')"
[ -n "$DEBS" ] || { echo "No .deb found in the download"; exit 1; }
# shellcheck disable=SC2086
sudo apt install -y $DEBS
cd ~

echo "== Node.js 22 + AI CLIs (native ARM64)"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt install -y nodejs
fi
sudo npm install -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli

echo "== Downloading MT5 installer"
wget -q -O ~/mt5setup.exe https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe

DIR="$(cd "$(dirname "$0")" && pwd)"
cp -n "$DIR/config.example.json" "$DIR/config.json" || true
chmod +x "$DIR/start_bridge.sh" "$DIR/start_mt5_arm.sh" 2>/dev/null || true

cat <<'TXT'

=====================================================================
 Done. Next steps - inside the Remote Desktop session, open a terminal:

   export WINEPREFIX=~/.mt5
   wineboot -u                               # create the Wine prefix
   WINEDEBUG=wininet wineboot -u             # Hangover 11.16 workaround (wine-mono download)
   winecfg -v=win11
   wine ~/mt5setup.exe                       # install MT5, log in to your broker

 Then start MT5 any time with:   ./start_mt5_arm.sh
 If MT5 won't start or crashes, try the other emulator:
   HODLL64=... (see https://github.com/AndreRH/hangover#running)

 AI logins:  codex login --device-auth  |  claude (/login)  |  gemini
 Bridge:     python3 ai_bridge.py --check  ->  --test  ->  ./start_bridge.sh
=====================================================================
TXT
