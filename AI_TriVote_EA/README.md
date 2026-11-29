# AI TriVote EA — self-learning ChatGPT + Claude + Gemini trading (no API keys)

On every new 15-minute bar, for **each symbol in the watchlist** (forex & metals), the EA:
1. Takes screenshots of the **M15, H1, H4 and D1** charts
2. Collects **open positions, pending orders, recent closed trades** and **economic-calendar news**
3. Hands everything to `ai_bridge.py`, which asks **ChatGPT, Claude and Gemini** at the same time through their **official command-line tools**, each in a fresh conversation **with internet access**:
   - **Codex CLI** for ChatGPT
   - **Claude Code** for Claude
   - **Gemini CLI** for Gemini

   They're logged in with your normal accounts, so no API keys.
4. Each AI answers BUY / SELL / HOLD with confidence, SL, TP and **which strategies** it used. It can stack up to 3.
5. The bridge decides by a **points-weighted vote**: at least 2 active AIs must agree. The EA trades with a risk multiplier that depends on points.

Every AI call is then **graded against real prices**. Points change each AI's vote weight, poor performers get benched, and strategies are promoted or retired by their points. Once a day the AIs do **deep web research** and review all past trades. They then **vote to add or remove symbols** and to propose or retire strategies. See [Points & self-learning](#points--self-learning-system).

```
MT5 EA ──writes──▶ MQL5/Files/AIBridge/<request>/  + market/ (prices) + context/ (deals, calendar, symbols)
                                │
                         ai_bridge.py  ──▶  codex / claude / gemini   (charts + data + learning context, web on)
                           learning.py ──▶  points ledger, grading, weights, strategies, daily research
                                │
MT5 EA ◀──reads─── response.txt   decision=BUY|sl|tp|risk_mult|reason   + control/watchlist.txt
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

## Points & self-learning system

### How an AI earns or loses points
Points are calculated **only by the bridge, from the real prices the EA exports**. Nothing an AI writes can change them.

| AI call | Graded how | Points |
|---|---|---|
| **BUY / SELL** | Virtual trade from the bid/ask at the moment of the call, with that AI's SL/TP, on the next 16 M15 bars (4 h), spread included | `R × (0.5 + confidence/200)`: +2R at 80% confidence = +1.8, a stop-out = -0.9 |
| **HOLD** | Did a clean 1.5 ATR move happen that it should have taken? Plus its **LEAN**, graded as a ¼-size virtual trade | missed move **-0.15 to -0.80** (adjusts itself, see below), choppy market **+0.05**, ± lean |
| No valid answer | — | **-0.20** |
| Daily **BIAS** call (research) | Price at research time vs the close of that day's D1 candle | right **+0.30**, wrong **-0.30** (NEUTRAL ±0.10) |

### Why it can't be cheated
- **The AIs have no write tools.** Codex runs in a read-only sandbox. Claude may only use Read, WebSearch and WebFetch. Gemini runs headless, where commands and file edits are blocked. They can read and browse, but can't touch any file.
- **Calls are locked before the outcome exists.** A call is written to the ledger the moment it's made, and the entry price comes from the EA, not the AI.
- **Grading is conservative:**
  - only bars that closed *after* the call count; the bar still forming is ignored
  - a bar that touches both SL and TP counts as a loss
  - SELL trades pay the spread
- **No gaming with silly levels.** A stop tighter than 0.5 ATR or wider than 3 ATR, or a target beyond 6 ATR, is replaced by the default 1.5 / 3 ATR. That stops anyone inflating R with a 1-pip stop.
- **HOLD isn't free.** Always saying HOLD to avoid losses costs points whenever a clean move is missed.
- **Text claims are ignored.** Only DECISION, CONFIDENCE, SL, TP and STRATEGIES are read. Something like "POINTS: +999" does nothing, and strategy names that aren't in the library earn nothing.
- **A tamper-evident ledger.** `state/ledger.jsonl` is hash-chained, and every score is recalculated from it. If anyone edits a line, the bridge refuses to start (`python3 ai_bridge.py --verify`).

### No hiding in HOLD, no freezing
Two failure modes are blocked: AIs that always pass to protect their points, and a system where they never agree, so nothing ever trades.

- **HOLD always costs something when markets move.** The bridge measures how often clean moves happen over the last 300 windows. It then sets the HOLD penalty so that an AI that always holds **loses about 0.15 points per call in any market**: quiet or trending, -0.15 per call either way.
  Simulation:
  - always HOLD: -0.15
  - HOLD with a random lean: -0.15
  - random BUY/SELL: about 0
  - skilled calls: positive

  Passing is the worst strategy, and the only way to gain points is to be right.
- **LEAN is required with HOLD.** "HOLD, lean BUY" is graded as a quarter-size virtual trade. A wrong lean makes the HOLD worse, a right lean softens it, so every call carries some risk.
- **PASSIVE flag.** An AI holding more than 85% of its last calls is marked PASSIVE in the scoreboard that every AI sees. Its points drop, its weight shrinks, and eventually it's benched.
- **Drought mode (safe).** After 48 decisions in a row with no trade (e.g. 12 hours with 4 symbols), the bridge stops requiring 2 full BUY/SELL votes and trades at **half size** when all of these hold:
  - one active AI calls BUY or SELL with **confidence ≥ 65** and has a decent record
  - another active AI agrees, or HOLDs with a LEAN the same way
  - **no** active AI votes or leans the other way

  The EA's news, spread and SL/TP rules still apply. The first trade ends the drought.
- Every AI is told the drought status in its prompt. `python3 ai_bridge.py --scores` shows the clean-move rate, the current HOLD penalty and the no-trade streak.

### How it adapts
- **Vote weights** come from each AI's average points over its last 40 graded calls, shrunk toward neutral while there's little evidence. Range 0.25-2.0.
- **Benching:** after 20 or more graded calls, an AI averaging below -0.3 points per call is benched. Its votes are ignored, but it keeps getting asked and graded, so it can earn its way back. At least 2 AIs are always active.
- **Risk multiplier:** the EA scales lots by the agreeing AIs' average weight and the track record of the strategies they used. Range 0.5-1.5, and the EA caps it with `InpMaxRiskMult`.
- **Learning through the prompt:** every request includes:
  - the scoreboard
  - that AI's own last graded calls
  - performance on the symbol
  - the strategy library and best stacked combos
  - today's research brief
  - that AI's own lessons
- **Strategies:** 8 starting strategies, such as trend pullback, breakout retest and liquidity sweep. AIs stack 1-3 per call.
  - New strategies from research start on **probation**: after 8 trades they're promoted if they average more than +0.05R, or retired below -0.2R.
  - An active strategy is retired if its last 20 trades average below -0.15R.
  - 2 of the 3 AIs can also vote to retire one.

### Daily deep research
Every weekday at `research.time_utc` (default 06:30 UTC, before London opens), all three AIs get a long prompt and search the web. The prompt includes:
- account info, the economic calendar and 30 days of closed trades
- the scoreboard, their own last 20 graded calls and per-symbol performance
- the strategy library, yesterday's brief and their own previous lessons

Each AI returns:
- a market summary and a bias per symbol
- `WATCHLIST_ADD` / `WATCHLIST_REMOVE`
- `STRATEGY_NEW` / `STRATEGY_RETIRE`
- 5 lessons

Then:
- **Symbols are added or removed only if 2 of 3 AIs vote for it**, forex & metals only, from the broker's list, with at most `watchlist.max_symbols`.
- The combined brief and each AI's lessons go into every request that day.
- Everything is archived in `state/research/<date>/`.

Commands:
```bash
python3 ai_bridge.py --scores        # scoreboard, strategy library, watchlist
python3 ai_bridge.py --verify        # check the ledger hasn't been edited
python3 ai_bridge.py --research-now  # run today's research immediately
```
**Back up `bridge/state/`.** It holds all the learning. Deleting it starts everything from zero.

## EA inputs (main ones)
| Input | Default | Meaning |
|---|---|---|
| `InpDryRun` | **true** | Only logs votes and decisions. **Set to false to trade for real.** |
| `InpSymbols` | "" | Starting watchlist, e.g. `EURUSD,XAUUSD` (empty = the chart's symbol). Broker suffixes such as `.m` are found automatically. |
| `InpUseBridgeWatchlist` | true | Let the daily AI vote add or remove symbols |
| `InpMaxSymbols` | 6 | Hard cap on symbols analysed per bar |
| `InpTriggerTF` | M15 | Analyse the watchlist on each new bar of this timeframe |
| `InpResponseTimeoutSec` | 600 | Gives up on a symbol's request after this many seconds |
| `InpLots` / `InpUseRiskPercent` / `InpRiskPercent` | 0.01 / false / 1% | Position size |
| `InpUseRiskMult` / `InpMaxRiskMult` | true / 1.5 | Scale lots by the bridge's points-based multiplier, never above this |
| `InpSL_ATR` / `InpTP_ATR` | 1.5 / 3.0 | Default SL/TP as a multiple of ATR (M15) |
| `InpUseAISLTP` | true | Uses the bridge's weighted SL/TP from the agreeing AIs when it is valid |
| `InpMaxPositions` | 1 | Max open positions per symbol in the same direction |
| `InpCloseOnOpposite` | true | Closes open positions when the decision flips |
| `InpMaxSpreadATR` | 0.25 | Skip entries when spread > 0.25 × ATR. This works for both forex and gold. |
| `InpNewsFilter` / `InpNewsBlockMinutes` | true / 30 | No new entries ±30 min around high-impact news |
| `InpChartTemplate` | "" | Template applied to the screenshot charts (e.g. one with EMAs/RSI) |

The EA reuses its 4 helper charts for every symbol, switching symbols as it goes, so memory stays low on small VPSs. Each request folder in `MQL5/Files/AIBridge/` keeps the screenshots, the prompt, each AI's full answer (`answer_*.txt`) and the final `decision.txt`.

## Bridge settings (`config.json`)
| Key | Meaning |
|---|---|
| `bridge_dir` | `""` = auto-detect, or the full path to `.../MQL5/Files/AIBridge` |
| `state_dir` | Points ledger and research archive (default `bridge/state`) |
| `web_access.trades` / `.research` | Internet for trade calls / daily research (both on) |
| `research.time_utc` / `.weekdays_only` | When the daily research runs (06:30 UTC, Mon-Fri) |
| `watchlist.max_symbols` / `.votes_needed` | Watchlist size limit (4) and votes needed to change it (2) |
| `learning.*` | Scoring settings: `horizon_bars`, `passivity_cost` (0.15), `lean_factor` (0.25), `passive_hold_rate` (0.85), `drought_decisions` (48), `drought_lead_conf` (65), `drought_risk_mult` (0.5), `bench_below`, `max_risk_mult` ... (see `learning.py`) |
| `answer_timeout_seconds` | Max time per AI per request (420) |
| `providers.<ai>.enabled` / `.model` / `.bin` / `.extra_args` | Per-AI settings. Claude defaults to `opus`; Codex and Gemini use their CLI default. |

## Important warnings
- **Usage limits:** every 15 minutes × each symbol = **96 requests a day per AI per symbol** (4 symbols = 384), each with 4 images and web search, plus the daily research. Codex and Claude Code use the **same limits as your ChatGPT / Claude plan**, and Gemini CLI has its own daily quota. If you hit limits, use fewer symbols, set `InpTriggerTF` to H1, or set `web_access.trades` to false (research keeps its web access).
- **Internet:** the AIs can read web pages. A malicious page could try to trick an AI (prompt injection), but the AIs have no tool that can write files, place trades or change points. The worst case is a bad vote, which the 2-of-3 rule and the scoring are there to absorb.
- **Keep the CLIs updated** (`sudo npm update -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli`). If one AI always shows `ERROR`, run `python3 ai_bridge.py --test` and read `ai_bridge.log`. Usually it needs a new login or an update.
- **Trading risk:** AI models are not reliable trading signals. Run it on a **demo account in dry-run mode** first. Nothing here is financial advice.
- The EA needs a live or demo chart; it doesn't run in the Strategy Tester.
