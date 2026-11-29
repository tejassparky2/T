# AI TriVote EA — ChatGPT + Claude + Gemini majority-vote trading (no API keys)

On every new 15-minute bar the EA:
1. Takes screenshots of the **M15, H1, H4 and D1** charts
2. Collects **open positions, pending orders, recent closed trades** and **economic-calendar news** (MT5 calendar)
3. Hands everything to `ai_bridge.py`, which asks **ChatGPT, Claude and Gemini** at the same time, each in a fresh conversation, through their **official command-line tools**:
   - **Codex CLI** for ChatGPT
   - **Claude Code** for Claude
   - **Gemini CLI** for Gemini

   Each tool is logged in with your normal account, the same subscription you use in the chat apps. No API keys.
4. Reads each answer (`DECISION: BUY / SELL / HOLD`, confidence, SL, TP)
5. **2 × BUY → buy, 2 × SELL → sell**, otherwise does nothing

```
MT5 EA ──writes──▶ MQL5/Files/AIBridge/<request>/   (4 PNG + prompt.txt + ready.flag)
                                │
                         ai_bridge.py  ──▶  codex exec   (ChatGPT)
                                       ──▶  claude -p    (Claude)
                                       ──▶  gemini -p    (Gemini)
                                │
MT5 EA ◀──reads─── response.txt     chatgpt=BUY|72|1.0845|1.0920 ...
```

---

## Ubuntu VPS setup (recommended)

MT5 is a Windows program, but MetaQuotes officially supports running it on Linux with **Wine**. It needs a screen, so the VPS gets a light desktop (XFCE) that you open with **Remote Desktop**. The AI CLIs and the bridge run natively on Linux.

**VPS size:** at least 2 vCPU and 4 GB RAM (MT5 under Wine plus 3 CLIs running at once). Ubuntu 22.04 or 24.04.

**x86_64 (AMD/Intel) is the supported setup.** Check with `uname -m`. If you have **two Oracle free servers** (an x86 micro + ARM), use the [split setup](#two-free-oracle-vps-x86-micro--arm-best-free-setup). If you only have ARM, see [ARM / Oracle free tier](#arm--oracle-cloud-free-tier-ampere-a1-experimental) below.

**Oracle Cloud notes:**
- Don't open port 3389 to the internet. Oracle's Ubuntu images block it by default (`iptables`), and that's good. Connect Remote Desktop through SSH instead:
  `ssh -L 3389:localhost:3389 trader@YOUR_VPS_IP`, then in Remote Desktop connect to `localhost`.
- Oracle can reclaim idle *Always Free* instances. A paid shape (or a Pay-As-You-Go account) avoids that.

### 1. Create a normal user (if you only have root)
```bash
adduser trader
usermod -aG sudo trader
su - trader
```

### 2. Copy this folder to the VPS and run the setup
```bash
git clone <this repo> ~/T && cp -r ~/T/AI_TriVote_EA ~/AI_TriVote_EA
cd ~/AI_TriVote_EA/bridge
bash setup_ubuntu.sh
```
This installs the XFCE desktop and xrdp, Node.js 22, the three CLIs, and downloads the official MT5 installer.

### 3. Install MT5 (inside Remote Desktop)
- From Windows, open **Remote Desktop Connection** and connect to your VPS IP. Log in as `trader`.
- Open a terminal on the desktop and run `~/mt5linux.sh`. It installs Wine and MT5. Follow the installer, then log in to your broker in MT5.

### 4. Log in to the three AIs (once, can be done over SSH)
```bash
codex login --device-auth     # shows a link + code: open it on your phone/PC, sign in with ChatGPT
claude                        # type /login, open the link, paste the code back, then /exit
gemini                        # choose "Sign in with Google", finish in the browser, then /quit
```
If Gemini can't open a browser on the VPS, start it with `NO_BROWSER=true gemini` and it will show a link instead.

Check them:
```bash
codex login status
claude auth status
```

### 5. Install the EA
MT5 lives inside the Wine folder `~/.mt5/drive_c/`. Copy the EA into the `MQL5/Experts` folder:
```bash
find ~/.mt5/drive_c -type d -path "*MQL5/Experts" 2>/dev/null     # find the folder
cp ~/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5 "<that folder>/"
```
In MT5: open **MetaEditor** (F4), open `AI_TriVote_EA.mq5`, press **Compile** (F7). Then:
- **Tools → Options → Expert Advisors**: tick *Allow algorithmic trading*
- Drag the EA onto a chart, e.g. EURUSD. It opens 4 helper charts (M15/H1/H4/D1) for the screenshots. Leave them open.

### 6. Start the bridge
```bash
cd ~/AI_TriVote_EA/bridge
python3 ai_bridge.py --check      # all 3 CLIs found + MT5 folder found?
python3 ai_bridge.py --test       # each AI should answer HOLD
./start_bridge.sh                 # leave running (restarts itself if it stops)
```
The bridge finds the MT5 folder by itself (`~/.mt5/...`). If you have several terminals, set `bridge_dir` in `config.json` to the full `.../MQL5/Files/AIBridge` path.

**Auto-start on boot (optional):** use the included systemd service:
```bash
mkdir -p ~/.config/systemd/user && cp ai-bridge.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now ai-bridge
sudo loginctl enable-linger $USER
journalctl --user -u ai-bridge -f          # live log
```
MT5 must also be running. Add it to XFCE's *Session and Startup → Application Autostart*, or just keep the Remote Desktop session open: closing the RDP window keeps the session running, logging out doesn't.

---

## Two free Oracle VPS: x86 micro + ARM (best free setup)
If you have **both** Oracle Always Free servers, split the work. Nothing gets emulated:

| Server | Runs | Why |
|---|---|---|
| **x86 micro** (`VM.Standard.E2.1.Micro`, 1/8 OCPU, 1 GB) | MT5 + the EA under normal Wine, on a virtual screen | MT5 is x86, so it runs natively. No emulator, no ARM crashes. |
| **ARM** (Ampere A1, 4 cores, 12 GB) | The 3 AI CLIs + the bridge | That's the heavy part, and it runs natively on ARM |

The ARM server mounts the micro's `~/.mt5` folder over SSH (`sshfs`, reconnects by itself), so the bridge reads the EA's requests as local files and needs no config.

```
x86 micro:  MT5 + EA ──writes──▶ ~/.mt5/.../MQL5/Files/AIBridge
                                          ▲ sshfs (SSH)
ARM:        ai_bridge.py ──▶ codex / claude / gemini ──▶ response.txt
```

**1. On the x86 micro** (as `ubuntu`):
```bash
git clone <this repo> ~/T && cd ~/T/AI_TriVote_EA/bridge/split
bash setup_mt5_x86_micro.sh
```
This adds 4 GB swap, a virtual screen, the Openbox window manager and VNC, plus a service that **restarts MT5 automatically if it crashes** and starts it on boot. Follow the printed steps:
- Open a VNC tunnel: `ssh -L 5901:localhost:5901 ubuntu@MICRO_IP`, then point a VNC viewer at `localhost:5901`
- Run `DISPLAY=:1 ~/mt5linux.sh` and click through the MT5 installer
- Log in to your broker, then install and attach the EA
- Close MT5, then run `systemctl --user enable --now mt5`

**2. On the ARM server:**
```bash
git clone <this repo> ~/T && cd ~/T/AI_TriVote_EA/bridge/split
bash setup_ai_arm.sh ubuntu@MICRO_IP          # use the private IP if both are in the same VCN
```
The first run prints one line to paste on the micro, which authorises the SSH key. Then run the script again. After that, log in to the 3 AIs, run `python3 ai_bridge.py --test`, and finally `systemctl --user enable --now ai-bridge`.

**Tips for the 1 GB micro:**
- Attach the EA to **one** chart and close every other chart. The EA opens its own 4.
- In **Tools → Options → Charts**, set *Max bars in chart* to `5000`
- Use EA inputs `InpShotWidth=1280`, `InpShotHeight=720`
- MT5 will start slowly (1/8 OCPU), but once it's running it barely uses CPU between bars
- Check memory with `free -h` on the micro. If swap is heavily used all the time, the micro is too small; consider a paid 1-2 GB x86 VPS.

Logs: `journalctl --user -u mt5 -f` (micro), `journalctl --user -u ai-bridge -f` (ARM).

## ARM / Oracle Cloud free tier (Ampere A1), experimental
MT5 is an x86 Windows program, so on ARM it needs an emulator. MetaQuotes doesn't support this. These two routes come from the community. **Run on a demo account for a few days before trusting it.**

The AI CLIs and the bridge run natively on ARM, so only MT5 is emulated.

First check: `getconf PAGESIZE` must print `4096`. Oracle's **Canonical Ubuntu** images do; pick that image, not Oracle Linux.

### Option A: Hangover (try this first)
[Hangover](https://github.com/AndreRH/hangover) is Wine for ARM64. It emulates only the Windows program, using the FEX emulator, and ships ready-made Ubuntu packages. It's the only Linux route with a reported MT5 success on an Oracle ARM VPS (one user's blog post).
```bash
cd ~/AI_TriVote_EA/bridge
bash setup_oracle_arm.sh        # desktop + xrdp + Hangover + AI CLIs
```
Then follow the steps it prints (inside Remote Desktop: create the Wine prefix and run `wine ~/mt5setup.exe`). Start MT5 later with `./start_mt5_arm.sh`. The bridge finds `~/.mt5` by itself.

### Option B: MT5 in Docker (Box64)
Uses [zidanomar/MetaTrader5-Docker](https://github.com/zidanomar/MetaTrader5-Docker). It runs MT5 through Box64 and Wine 10, and Wine is kept on 10 because Wine 11 triggers MT5's "debugger found" check. You use the MT5 desktop **in your browser**, so no xrdp is needed. Users have reported Box64 failures with MetaTrader, including a crash on an Oracle Ampere A1, and I found no ARM user reporting this image working, so try Hangover first.
```bash
cd ~/AI_TriVote_EA/bridge
bash setup_docker_arm.sh
```
- Builds the image, starts MT5 in `~/mt5docker`, installs the AI CLIs, and sets `bridge_dir` for you
- Open it from your PC: `ssh -L 3000:localhost:3000 ubuntu@YOUR_VPS_IP`, then go to http://localhost:3000. The password is in `~/mt5docker/.env`.
- The EA goes in `~/mt5docker/config/.wine/drive_c/Program Files/MetaTrader 5/MQL5/Experts/`

**User reports (as of Nov 2026):** no route has confirmed long-term stability on Oracle ARM. Box64 (used by the Docker image) has the most failure reports: MT5 closing seconds after start, "a debugger has been found", and a crash on Ampere A1. The most success reports come from **Windows 11 ARM** (built-in x64 emulation), but installing Windows on an Oracle A1 server isn't officially supported.

**What to expect on ARM:** MT5 starts slower and uses more CPU than on x86. Check these before going live:
- broker login stays connected
- the 4 helper charts update
- screenshots appear in `MQL5/Files/AIBridge`
- the EA can open and close a demo trade

If either route breaks after an MT5 update, the reliable fix is a small x86 VPS.

---

## Windows VPS setup (also works)
1. Install **Python 3.9+** and **Node.js 20+**
2. Run `bridge\install_windows.bat`, then log in: `codex login`, `claude` (then `/login`), `gemini`
3. Copy the EA into MT5 (`File → Open Data Folder → MQL5\Experts`), compile, attach to a chart
4. `python ai_bridge.py --check`, then `start_bridge.bat`

---

## EA inputs (main ones)
| Input | Default | Meaning |
|---|---|---|
| `InpDryRun` | **true** | Only logs votes and decisions. **Set to false to trade for real.** |
| `InpTriggerTF` | M15 | Ask the AIs on each new bar of this timeframe |
| `InpMinVotes` | 2 | Votes needed (2 of 3) |
| `InpResponseTimeoutSec` | 420 | Gives up on a request after this many seconds |
| `InpLots` / `InpUseRiskPercent` / `InpRiskPercent` | 0.01 / false / 1% | Position size |
| `InpSL_ATR` / `InpTP_ATR` | 1.5 / 3.0 | Default SL/TP as a multiple of ATR (M15) |
| `InpUseAISLTP` | true | Uses the average SL/TP of the agreeing AIs when it is valid |
| `InpMaxPositions` | 1 | Max open positions in the same direction |
| `InpCloseOnOpposite` | true | Closes open positions when the majority flips |
| `InpNewsFilter` / `InpNewsBlockMinutes` | true / 30 | No new entries ±30 min around high-impact news |
| `InpChartTemplate` | "" | Template applied to the screenshot charts (e.g. one with EMAs/RSI) |

Each request folder in `MQL5/Files/AIBridge/` keeps the screenshots, the prompt, each AI's full answer (`answer_*.txt`) and the final `decision.txt`, so you can see why every trade was taken.

## Bridge settings (`config.json`)
| Key | Meaning |
|---|---|
| `bridge_dir` | `""` = auto-detect, or the full path to `.../MQL5/Files/AIBridge` |
| `answer_timeout_seconds` | Max time per AI (default 300) |
| `providers.<ai>.enabled` | `false` turns that AI off (then the other two must both agree) |
| `providers.<ai>.model` | Model to use. Claude defaults to `opus` (latest Opus). Codex and Gemini use their CLI's default model. Run `gemini --list-models` to see Gemini's. |
| `providers.<ai>.bin` | Full path to the CLI if it isn't on `PATH` |
| `providers.<ai>.extra_args` | Extra command-line options, e.g. Codex `["-c","model_reasoning_effort=\"high\""]` |

Each CLI is limited to reading the chart images: Codex uses a read-only sandbox, Claude may only use its Read tool, and Gemini runs headless, where anything that needs approval (commands, file edits) is blocked.

## Important warnings
- **Usage limits:** asking every 15 minutes is 96 requests a day per AI, each with 4 images. Codex and Claude Code use the **same limits as your ChatGPT / Claude plan**, and Gemini CLI has its own daily quota. If you hit limits, set `InpTriggerTF` to H1 (24 requests a day).
- **Keep the CLIs updated** (`sudo npm update -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli`). If one AI always shows `ERROR`, run `python3 ai_bridge.py --test` and read `ai_bridge.log`. Usually it needs a new login or an update.
- **Trading risk:** AI models are not reliable trading signals. Run it on a **demo account in dry-run mode** first. Nothing here is financial advice.
- The EA needs a live or demo chart; it doesn't run in the Strategy Tester.
