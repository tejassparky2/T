#!/usr/bin/env bash
# SPLIT SETUP, part 1 of 2 - run on the small x86 VPS (e.g. Oracle Always Free VM.Standard.E2.1.Micro, 1 GB RAM).
# Runs MT5 natively under Wine (x86, no emulation) on a virtual screen (Xvfb), with VNC for when you need to see it.
# The AI CLIs + bridge run on the ARM VPS (setup_ai_arm.sh), which reads MT5's files over SSH.
set -euo pipefail

[ "$(uname -m)" = "x86_64" ] || { echo "Run this on the x86 (Intel/AMD) VPS."; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user (e.g. ubuntu), not root."; exit 1; }

echo "== 4 GB swap (1 GB RAM is not enough for MT5 + Wine on its own)"
if ! swapon --show | grep -q '/swapfile'; then
  sudo fallocate -l 4G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-mt5-swap.conf >/dev/null
sudo sysctl -q -p /etc/sysctl.d/99-mt5-swap.conf

echo "== Virtual screen + tiny window manager + VNC"
sudo apt update
sudo apt install -y xvfb x11vnc openbox wget curl
mkdir -p ~/.vnc
if [ ! -f ~/.vnc/passwd ]; then
  PW="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 8)"
  x11vnc -storepasswd "$PW" ~/.vnc/passwd >/dev/null
  echo "$PW" > ~/.vnc/password.txt && chmod 600 ~/.vnc/password.txt ~/.vnc/passwd
fi

U=~/.config/systemd/user; mkdir -p "$U"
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
Description=VNC for the MT5 screen (localhost only - use an SSH tunnel)
Requires=mt5-display.service
After=mt5-display.service
[Service]
ExecStartPre=/bin/sleep 2
ExecStart=/usr/bin/x11vnc -display :1 -localhost -rfbport 5901 -forever -shared -rfbauth %h/.vnc/passwd -quiet
Restart=always
[Install]
WantedBy=default.target
UNIT
cat > "$U/mt5.service" <<'UNIT'
[Unit]
Description=MetaTrader 5 (restarts automatically if it crashes)
Requires=mt5-display.service
After=mt5-wm.service
[Service]
Environment=DISPLAY=:1
Environment=WINEPREFIX=%h/.mt5
Environment=WINEDEBUG=-all
ExecStartPre=/bin/sleep 5
ExecStart=/usr/bin/wine "%h/.mt5/drive_c/Program Files/MetaTrader 5/terminal64.exe"
Restart=always
RestartSec=30
[Install]
WantedBy=default.target
UNIT
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now mt5-display mt5-wm mt5-vnc

echo "== Wine + MT5 (official MetaQuotes installer; the MT5 setup window opens on the virtual screen)"
cd ~
wget -q -O mt5linux.sh https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5linux.sh
chmod +x mt5linux.sh
cat <<TXT

=====================================================================
 Screen + VNC are running. Now install MT5:

 1. From your PC open a tunnel:  ssh -L 5901:localhost:5901 $USER@THIS_VPS_IP
    and connect a VNC viewer (e.g. RealVNC Viewer, TigerVNC) to  localhost:5901
    VNC password: $(cat ~/.vnc/password.txt)
 2. On this VPS run:   DISPLAY=:1 ~/mt5linux.sh
    and click through the MT5 installer in the VNC window.
 3. In MT5: log in to your broker, copy + compile the EA, attach it to ONE chart.
    Tools > Options > Charts: Max bars in chart = 5000 (saves RAM).
    EA inputs on this small VPS: InpShotWidth=1280, InpShotHeight=720.
 4. Close MT5, then let systemd run it (auto-restart on crash, starts on boot):
        systemctl --user enable --now mt5
 5. On the ARM VPS run:  bash setup_ai_arm.sh $USER@THIS_VPS_IP
=====================================================================
TXT
