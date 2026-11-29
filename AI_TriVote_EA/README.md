# AI TriVote EA — self-learning ChatGPT + Claude + Gemini trading (no API keys)

On every new bar of the decision timeframe (default M15; H1 or H4 also work), for **each symbol in the watchlist** (forex & metals), the EA:
1. Takes screenshots of the **M15, H1, H4 and D1** charts (on every other request in the default A/B mode) and computes the **key numbers as text**: ATR per timeframe, D1/H4 trend, swing highs/lows, nearest round numbers, session
2. Collects **open positions, pending orders, recent closed trades** and **economic-calendar news**
3. Hands everything to `ai_bridge.py`, which asks **ChatGPT, Claude and Gemini** at the same time through their **official command-line tools**, each in a fresh conversation **with internet access limited to an allowlist** of official sources and major news wires:
   - **Codex CLI** for ChatGPT
   - **Claude Code** for Claude
   - **Gemini CLI** for Gemini

   They're logged in with your normal accounts, so no API keys.
4. Each AI answers BUY / SELL / HOLD with SL, TP, **which strategies** it used (up to 3), and a **probability forecast** (P_UP / P_DOWN / P_NEITHER).
5. The bridge decides by an **equal-weight 2-of-3 vote**. The EA sizes every trade at a **fixed % risk** and enforces **hard risk limits in code** (see [Risk limits](#risk-limits-enforced-by-the-ea)).

Every AI call is then **graded against real prices, after costs**, and compared with **null baselines** (random entries, a simple trend rule, never trading). Strategies are promoted or retired only on a long, statistically clear record. Once a day the AIs do **web research**. They then **vote to add or remove symbols** and to propose or retire strategies. See [Scoring & self-learning](#scoring--self-learning-v3).

> **Honest expectation.** No rigorous study so far shows that LLMs have a durable trading edge in FX or gold (see `reports/Improving AI TriVote trading system.md`). Treat TriVote as a live experiment: small fixed risk, hard limits, and a scoreboard that can tell skill from luck.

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

## Scoring & self-learning (v4)

v3 implemented the P0/P1 recommendations in `reports/Improving AI TriVote trading system.md`; v4 adds the remaining items from the report and the five `research_notes/`. The old rules rewarded stated confidence, punished HOLD, counted the same price move many times and sized trades on noise; they are gone. Old ledgers are **re-scored automatically** under the new rules, because every score is recomputed by replaying the ledger.

### How a call is graded
Points are calculated **only by the bridge, from the real prices the EA exports**. Nothing an AI writes can change them.

| What | Graded how | Score |
|---|---|---|
| **BUY / SELL** | Virtual trade with that AI's SL/TP over the next 16 bars of the decision timeframe (the EA closes live trades at the same horizon), spread included. With the EA's M1 export it starts **when the answers arrived**, at the price then (exactly when the EA could trade), so a bar touching SL and TP is rarely ambiguous. | **net R** = R − commission − a small hurdle (τ = 0.04R). Confidence does **not** change the score. |
| **HOLD** | — | **0**. Staying out is neither punished nor rewarded. |
| **Probability forecast** (every call, HOLD included) | P_UP / P_DOWN / P_NEITHER that the bid touches +1.5 ATR or −1.5 ATR first, or neither, within 16 bars | Multi-class **Brier score** relative to 1/3-1/3-1/3 (a proper scoring rule: honesty is the best strategy). A **separate stream**: it never changes votes or size. |
| **Daily bias** (research) | P_UP that today's D1 candle closes above the price at research time | 0.3 × (1 − 4(p − y)²): 50/50 scores 0, confident misses cost most. Separate stream. |
| No valid answer (timeout, quota) | — | **Abstention**, tracked as the AI's error rate. Not points. |

Commission defaults to 0.05 × ATR(M15) per round trip. Set your broker's real cost per symbol in `learning.commission_price` (price units, e.g. `{"EURUSD": 0.00008}`).

### Why HOLD = 0 doesn't let the AIs hide
- **The AIs never see a score.** No scoreboard, no formula, no results in their prompts, and every call is a fresh session with no memory. A model can't steer towards a number it never sees. Scores are for *you* and the bridge.
- **HOLD is still graded.** Every call, HOLD included, carries P_UP / P_DOWN / P_NEITHER, scored with a proper rule against simple base rates (climatology). Holding through a move you called unlikely costs forecast score.
- **Always-HOLD is visibly worthless:** 0 net R, the same as the `_flat` baseline. Credit comes only from beating 0 after costs.
- **Freezing is monitored, not forced.** If an AI answers HOLD on ≥ 95% of 50 calls, or the system makes 200 decisions without a trade, an **alert** appears in the log and on the EA chart. The fix is a slower timeframe or better inputs, not pressure on the models; there is no evidence forced trades help.
- The old HOLD penalty did the opposite: it made a coin-flip trader paying spread outscore a correct abstainer.

### Counting honestly: episodes, not calls
A call every 15 minutes over a 4-hour horizon means consecutive calls share most of the same price path. The bridge merges them into **episodes**: same AI, same direction, same cluster, while an earlier call of that episode is still running. **All USD legs count as one cluster** (long EURUSD, long GBPUSD, long XAUUSD and short USDJPY are one short-dollar bet). Every statistic below is per episode, and each strategy is credited **once per episode**, not once per AI.

Rough guide: with sd(R) ≈ 1.2, an edge of +0.2R needs about 100 independent episodes to show, and +0.1R about 400. That takes months at this cadence.

### Votes, benching, size
- **Equal weights.** Every active AI's vote counts the same. A shrinkage weight is computed **in shadow** (`--scores`) so it can be compared with equal weights before anyone switches it on (`learning.weighting`).
- **Benching** needs at least 100 episodes **and** a 95% posterior probability that the AI's edge is below −0.05R. At least 2 AIs are always active. Benched AIs keep being graded.
- **Size multiplier** from the bridge is **1.0 or less**, never more. It only falls below 1.0 when the strategies cited have a negative posterior edge (floor 0.5).
- **Drought mode** (forcing trades after a no-trade streak) is **off** by default (`learning.drought_decisions = 0`); there is no evidence it helps.

### Strategies
- 8 seed strategies: 3 active (trend pullback, breakout retest of round numbers, fundamental bias) and 5 `unproven`. Old ledgers are migrated once. AIs cite 1-3 per trade.
- New strategies from research start on **probation** (max 3 probation slots at once).
- **Promotion** needs ≥ 30 episodes, P(edge > 0) ≥ 0.9 under a skeptical prior N(0, 0.1²), and a Benjamini-Hochberg test across **every strategy ever tried** (the library is a multiple-testing engine).
- **Retirement:** probation strategies at P(edge < 0) ≥ 0.9; active strategies by a CUSUM on episode R (h = 30), which rarely kills a genuinely positive strategy by bad luck. 2 of 3 AIs can also vote to retire one.

### Baselines: is there any edge at all?
On every request the bridge also records, and grades identically:
- `_random`: a random BUY/SELL with the default SL/TP geometry
- `_trend`: BUY if the last D1 close is above its 20-day average, else SELL
- `_flat`: never trading (0 by definition)
- `_ensemble`: the bridge's actual decision
- `_live`: the **real fills** the EA reports back (`fill.txt`), including slippage
- `_drought`: drought-mode trades, if you enable it, kept out of everything else
- `_ref`: the outcome of **both** a default BUY and SELL. This powers the analytics below.

Until `_ensemble` beats `_random` and `_trend` after costs over several hundred episodes, the honest assumption is that the system has no edge.

### Analytics (`python3 ai_bridge.py --scores`)
- **Permutation test:** each voter's BUY/SELL/HOLD is shuffled across the symbols of the same cycle, 1,000 times. A small p means it picks the *right* symbols and directions, not just any. It needs at least 2 symbols per cycle.
- **Probability skill vs climatology:** does the AI forecast better than walk-forward base rates?
- **Calibration table:** forecast vs observed frequency, 5 bins.
- **Correlated errors:** when two AIs are both wrong, how often on the same side. Near 1.0 means 2-of-3 protects less than it seems.
- **Direction bias:** each AI's share of BUY calls vs the market's share of up-first moves.
- **H1 geometry shadow:** every directional call is also graded with H1 stops and an H1 horizon (`<ai>@H1`). If H1 wins clearly, set `InpTriggerTF=H1`.
- **Splits:** results with vs against the D1 trend, and charts+numbers vs numbers only (the A/B test, `InpChartsMode=2`).
- **By model:** results per model version.

### Adaptive layer: many strategies + machine learning + reinforcement learning + LLMs
TriVote is no longer one strategy. On every request the bridge (`adaptive.py`):
1. **Computes the market context** from closed H1/D1 bars:
   - D1 trend and trend strength
   - volatility percentile over ~1 year
   - H1 slope and 20-bar momentum
   - distance from the 20-bar mean, position in the recent range
   - **regime** = trend (up / down / range) × volatility (hi / lo)
2. **Runs a stacked library of 18 arms** (`adaptive.py` → `ARMS_DOC`), each giving BUY, SELL or nothing:

| Family | Strategies |
|---|---|
| trend | trend pullback, EMA20/50 cross, MACD turn, H1 momentum, 60-day time-series momentum (once per new D1 bar) |
| breakout | 20-bar breakout, 20-day Donchian (once per new D1 bar), Bollinger squeeze break, inside-bar break |
| reversion (only without a D1 trend) | 2-sd mean reversion, RSI(14) extremes, range-edge fade |
| levels | round-number break (Osler), previous-day high/low break |
| **stacked** | **stack2**: 2+ strategies agree, none against. **stack3**: 3+ agree. **stack_ai**: 2+ strategies and the 3-AI vote agree |
| ai | the 3-AI majority vote |
3. **Reinforcement learning, a contextual bandit:** Thompson sampling picks the arm with the best *sampled* edge **for the current regime**, or stays flat.
   - It starts from a skeptical prior (edge ~ N(0, 0.1²) R), with a three-level hierarchy: **family → arm → arm in this regime**. A new or rarely firing strategy borrows evidence from its family until it has its own.
   - So it explores while it knows little, moves toward what works regime by regime, and drops proven losers.
4. **Machine learning, a meta-model:** a ridge regression predicts each candidate's **net R after costs** from its context: trend, momentum, RSI, 3-month momentum, volatility, regime, the strategy family, **how many strategies agree and disagree (stacking)**, and the AIs' probabilities and agreement. It acts only after 150 graded samples and refits every 25 new ones, on outcomes already known at the time (walk-forward).
5. **LLMs:** the 3 AIs are an arm, a source of features (their probabilities and agreement feed the meta-model), and researchers that propose challengers.

**Learning without fooling itself:**
- Every arm, the bandit's pick and the meta-model's pick are recorded **before** the outcome, then graded like everything else: net R after costs, in episodes, **per regime**.
- At first start the bridge enters two challengers: `decision_source=bandit` and `decision_source=meta`. They are tested **forward-only against the AI vote**.
- If one wins with the multiplicity-corrected margin, it becomes the champion. Live trades are then picked by the bandit or meta-model, and the AI vote becomes one input among several.
- While the bandit is still unsure (P(edge > 0) < 0.8) it trades at half size.
- `--scores` → ADAPTIVE LAYER shows each arm by regime.

**Why many strategies are safe here:** the bandit and the meta-model are judged as **whole systems** on their forward record. A bigger library gives the learner more to choose from, but it can't sneak a lucky strategy into live trading. Daily strategies fire once per new daily bar, not all day, so they don't inflate the stacking counts.

**Why a bandit and not deep reinforcement learning?** A few hundred independent trades a year is far too little data for deep RL on price, which overfits and rarely survives live trading. A contextual bandit is the kind of RL that fits this amount of data.

### Champion / challenger: the system improves itself, safely
Like a code workflow where agents propose changes and the better one is merged into main:
- **Champion** = the live decision settings (main).
- **Challengers** = proposed changes. Each AI may propose one per day in its research (`CHALLENGER:` line), or you add one by hand.
- **The menu is bounded.** A challenger can only change these settings, within hard limits:
  - `min_votes` (2-3)
  - `allow_lone`
  - `trend_filter` (with D1 trend)
  - `max_spread_atr`
  - `min_prob_edge`
  - `block_server_hours`
  - `skip_unproven_only`
  - fixed `sl_atr` / `tp_atr` instead of the AIs' levels

  Risk size and the EA's limits are never on the menu.
- **No extra AI calls.** Every request already logs every AI's vote and the outcome of **both** directions, so each challenger is graded on exactly the same requests as the champion. It's graded **forward only**, from the moment it was added, never on the past.
- **Merging into main needs proof, not a good week.** The challenger must beat the champion over **≥ 20 trading days**, on **≥ 20 requests** where they decide differently, with a t-statistic on the daily difference above a bar that **rises with every challenger ever tried**: 1.64 for the first, 2.24 after 4, 2.58 after 10. Testing many ideas makes a lucky winner likely, and the rising bar corrects for that.
- **Retirement:** clearly worse (t ≤ −2 after 20 days) or no clear difference after 60 days. At most 3 run at once.
- **Merge:** automatic by default (`learning.auto_promote`). With `false`, a winner shows as `ready` and waits for you.

```bash
python3 ai_bridge.py --champion                          # live settings, challengers with their scores, history
python3 ai_bridge.py --challenge '{"trend_filter": "with_d1"}'
python3 ai_bridge.py --promote c2                        # merge now
python3 ai_bridge.py --retire c2
python3 ai_bridge.py --revert                            # undo the last champion change
```
The AIs see the champion, the challengers' results and the menu **only in the daily research** (system improvement), never in trade prompts (each vote stays independent).

### Own-record feedback A/B test
On half of the requests (chosen by a hash, independent of the charts test), each AI also sees a short summary of **its own** record: episodes, average net R, per symbol, with a reminder that small samples are mostly luck. It never sees rivals' results or votes. `--scores` → SPLITS shows `feedback:on` vs `feedback:off`. Nobody has tested this on LLM traders, so it's measured, not assumed. Switch it off with `prompt.feedback_ab: false`.

### Gates the bridge applies before answering the EA
- **Abnormal spread:** no trade when the spread is more than 2× the median for that symbol and hour (after 20 samples). This catches rollover and news widening.
- **Web-driven flip:** if *every* agreeing AI cites web pages and the symbol was flat at the last decision, size is halved. Shared fake news is the main way a 3-of-3 vote goes wrong.
- **Unproven strategies:** liquidity sweep, session breakout, news momentum, range reversion and momentum divergence have no supporting evidence. They start as `unproven`: still citable and tracked, but a trade that cites *only* unproven strategies is taken at half size until they earn promotion.

### The AIs are kept independent
Trade prompts contain **no** scoreboard, rivals' results, PASSIVE flags, drought pressure, scoring formula or shared research brief. Three models that read the same consensus vote like one. Each AI sees the market data, the strategy names and, optionally, its **own** lessons from its daily review (`prompt.include_own_lessons`). The daily research prompt shows only the AI's own aggregate record. The shared brief is still written to `state/brief_latest.md`, for humans only.

### Web access and private data
- **No account data next to the web.** The trade prompt shows open positions without lot sizes or money (just "in profit / in loss") and past trades as WIN/LOSS only. Balance, equity, leverage and deal history are never sent while research has web access.
- **Domain allowlist** (`web_access.allowed_domains`, default: central banks, statistics offices, major wires, calendars):
  - **Claude:** enforced. WebFetch is only allowed for those domains (and their `www.`).
  - **Gemini:** its `web_fetch` tool is switched off (search only), because it has no domain filter.
  - **Codex:** an instruction only, because it has no domain filter. That's why cited URLs are logged.
- **Provenance:** every answer's SHA-256 and every URL it cites go into the ledger. URLs outside the allowlist are logged as warnings.

### Reliability of the CLI calls
- **Evidence log:** each AI's exact prompt is saved as `prompt_<ai>.txt` in the request folder, with its hash in the ledger.
- **CLI versions** are written to the ledger at every start (`--check` prints them), so a silent CLI update is visible.
- **Daily call budget** per provider (`providers.<ai>.daily_budget`). When it's exhausted the AI abstains, instead of burning quota mid-session.
- **Fallback** per provider (`providers.<ai>.fallback`), tried once when a call fails. For example the same CLI with an API key: `{"env": {"ANTHROPIC_API_KEY": "..."}}`. Fallback answers are marked `(fallback)` in the model field.
- `@` is stripped from Gemini prompts, because Gemini `-p` reads `@word` as a file.
- **Pause on usage limits** (idea from HKUDS/AI-Trader's price fetcher):
  - a CLI that reports a usage or rate limit (429, quota, capacity, …) is paused for 30 min instead of being called and failing on every request
  - repeated limits double the pause, up to 4 h; a success resets it
  - 3 plain errors in a row pause it for 5 min
  - while paused the AI abstains, or its `fallback` answers directly
- **CSV export:** `python3 ai_bridge.py --export out/` writes four tables from the verified ledger, for Excel or pandas:
  - `calls.csv`: every graded call, with model, probabilities, score and variant
  - `requests.csv`: every request, with all votes and the score of a BUY and of a SELL
  - `decisions.csv`
  - `challengers.csv`
- **Alerts** (bridge log and EA chart, never the AIs):
  - persistent HOLD
  - a CLI failing ≥ 30% of recent calls
  - a model change
  - 200 decisions without a trade

### The model that actually answered
CLIs switch models silently (for example Gemini falling back from Pro to Flash). The bridge reads the real model from each CLI's own output and stores it on every call:
- Claude and Gemini: from their JSON output
- Codex: from its startup header

`--scores` shows results **per model**.

### Why it can't be cheated
- **The AIs have no write tools.** Codex runs in a read-only sandbox. Claude may only use Read, WebSearch and allowlisted WebFetch. Gemini runs headless, where commands and file edits are blocked.
- **Calls are locked before the outcome exists.** Entry price comes from the EA, not the AI.
- **Conservative grading:** only bars that closed after the call count; a bar touching both SL and TP counts as a loss; SELL pays the spread.
- **No gaming with silly levels:** stops outside 0.5-3 ATR or targets beyond 6 ATR are replaced with 1.5 / 3 ATR.
- **Text claims are ignored.** "POINTS: +999" does nothing; unknown strategy names earn nothing.
- **Tamper-evident ledger:** `state/ledger.jsonl` is hash-chained; if anyone edits a line, the bridge refuses to start (`python3 ai_bridge.py --verify`).

### Daily research
Every weekday at `research.time_utc` (default 06:30 UTC), each AI researches the market on its own and returns:
- a market summary
- a bias with P_UP per symbol
- watchlist and strategy votes
- up to 5 lessons for itself

Symbols are added or removed only if **2 of 3 AIs** vote for it, forex & metals only, from the broker's list, with at most `watchlist.max_symbols`. Everything is archived in `state/research/<date>/`.

Commands:
```bash
python3 ai_bridge.py --scores        # AI records, ensemble vs baselines, per-model results, strategies
python3 ai_bridge.py --verify        # check the ledger hasn't been edited
python3 ai_bridge.py --research-now  # run today's research immediately
```
**Back up `bridge/state/`.** It holds all the learning. Deleting it starts everything from zero.

## Risk limits (enforced by the EA)
These sit in the MQL5 code, where orders are accepted, so no prompt or bridge bug can route around them. The inputs can only **tighten** them; values above the `HARD_*` caps at the top of the EA (or ≤ 0) fall back to the cap.

| Limit | Default | What happens |
|---|---|---|
| Risk per trade | **0.5%** of equity (hard cap) | Every trade is sized so a stop-out loses at most this. Fixed-lot mode is capped by it too. Lots are **never rounded up** to the broker minimum. If the minimum lot would risk more, the trade is skipped. |
| Silver | 0.5 × normal risk | XAG trades risk half (ESMA caps silver leverage lower than majors). |
| Daily loss stop | −2% of the day's starting equity (open P/L included) | No new entries for the rest of the server day. |
| Weekly loss stop | −5% of the week's starting equity | No new entries until next week. |
| Drawdown | −5% from peak: half size. **−10%: halt** | The halt is permanent (paper mode) until you set `InpResetDDHalt=true` once. |
| USD exposure | open risk on one USD side ≤ 1.5 × one trade's risk | A second same-side USD trade is shrunk to fit, or skipped. XAUUSD/XAGUSD count as USD legs. |
| Total open risk | ≤ 2% of equity | Same shrink-or-skip rule. |
| Friday | no entries from 18:00 UTC, **all EA positions closed from 20:00 UTC** | No weekend gaps. |
| Time exit | auto = 16 bars of the decision timeframe (240 min on M15) | Positions close at the bridge's grading horizon, so the graded trade and the traded trade match. |
| Tier-1 news | NFP, US CPI, FOMC/Fed, ECB/BoE/BoJ: no entries −30 / **+60 min** (FOMC +90 for the press conference); **open positions closed 15 min before** | Other high-impact news: ±30 min. Metals follow the USD events. |
| Fix and data windows | no entries 15:55-16:05 London (15:45-16:10 on the last business day of the month) and 14:55-15:05 GMT | London summer time is handled. |
| Rollover / Tokyo open | no entries from 1 h before to 30 min after 17:00 New York, or in the 00:00 GMT hour | Wide spreads and swap. US summer time is handled. |
| Loss streak | 7 losing trades in a row: half size | Streaks of 7-8 are normal at a 35-40% win rate, so this is a brake, not a verdict. |
| Volatility regime | ATR(D1) above its 1-year 90th percentile: half size | Volatility scaling cuts tail losses. |
| Cooldown | 30 min after an EA position on that symbol closed | Against flip-flopping and over-trading. |
| Bridge heartbeat | 180 s | The bridge writes `control/heartbeat.txt` every 15 s. If it goes stale, no new entries. **An old (v2) bridge writes no heartbeat, so the v3 EA won't open trades with it.** |
| Price drift | 0.25 × ATR | Entry skipped if price moved more than this while the AIs were thinking. |
| Spread | 0.15 × ATR(M15) | Tighter than before (0.25), because spread alone could cost 0.17R per trade. |

The day/week starting equity, the peak and the halt flag are kept in MT5 global variables (`AI3_<magic>_*`), so restarting the EA doesn't reset them. Deposits and withdrawals move equity, so after one, reset with `InpResetDDHalt=true`. The current state is shown in the chart comment.

## EA inputs (main ones)
| Input | Default | Meaning |
|---|---|---|
| `InpDryRun` | **true** | Only logs votes and decisions. **Set to false to trade for real.** |
| `InpSymbols` | "" | Starting watchlist, e.g. `EURUSD,XAUUSD` (empty = the chart's symbol). Broker suffixes such as `.m` are found automatically. |
| `InpUseBridgeWatchlist` | true | Let the daily AI vote add or remove symbols |
| `InpMaxSymbols` | 6 | Hard cap on symbols analysed per bar |
| `InpTriggerTF` | M15 | **Decision timeframe.** H1 cuts costs per trade roughly in half and AI calls by 4×; check the H1 shadow in `--scores` first |
| `InpHorizonBars` | 16 | Grading horizon / time exit in bars of the decision timeframe |
| `InpChartsMode` | 2 | 0 = charts + numbers, 1 = numbers only, **2 = alternate (A/B test)**. Charts have no proven value over numbers. |
| `InpExportM1Bars` | 1500 | M1 bars exported so grading can start at the answer time (must cover the horizon: 1500 = 25 h) |
| `InpResponseTimeoutSec` | 600 | Gives up on a symbol's request after this many seconds |
| `InpUseRiskPercent` / `InpRiskPercent` | true / 0.5% | Fixed % risk per trade (hard cap 0.5%). `InpLots` is only used when risk-% is off, and is still capped. |
| `InpUseRiskMult` / `InpMaxRiskMult` | true / 1.0 | Apply the bridge's multiplier, which can only reduce size (hard cap 1.0) |
| `InpSL_ATR` / `InpTP_ATR` | 1.5 / 3.0 | Default SL/TP as a multiple of ATR (M15) |
| `InpUseAISLTP` | true | Uses the bridge's SL/TP from the agreeing AIs when it is valid |
| `InpMaxPositions` | 1 | Max open positions per symbol in the same direction |
| `InpCloseOnOpposite` | true | Closes open positions when the decision flips |
| `InpMaxSpreadATR` | 0.15 | Skip entries when spread > 0.15 × ATR(M15) |
| `InpMaxDriftATR` | 0.25 | Skip entries when price moved more than 0.25 × ATR since the request |
| `InpCooldownMin` | 30 | No new entry on a symbol for 30 min after an EA position there closed |
| `InpNewsFilter` / `InpNewsBlockMinutes` | true / 30 | No new entries ±30 min around high-impact news |
| `InpTier1AfterMin` / `InpTier1FlattenMin` | 60 / 15 | Tier-1 block after the release / close positions this long before one |
| `InpFixBlock` / `InpRolloverBlock` | true / true | Fix and 15:00 GMT windows / rollover and Tokyo-open windows |
| Risk limits group | see [Risk limits](#risk-limits-enforced-by-the-ea) | `InpDailyLossPct`, `InpWeeklyLossPct`, `InpDDHalvePct`, `InpDDHaltPct`, `InpResetDDHalt`, `InpMaxUSDRiskMult`, `InpMaxTotalRiskPct`, `InpXAGRiskFactor`, `InpFridayFlat`, `InpFridayNoEntryUTC`, `InpFridayCloseUTC`, `InpMaxHoldMinutes` (0 = auto, −1 = off), `InpLossStreak`, `InpVolRegimeHalve`, `InpHeartbeatMaxSec` |
| `InpChartTemplate` | "" | Template applied to the screenshot charts (e.g. one with EMAs/RSI) |

The EA reuses its 4 helper charts for every symbol, switching symbols as it goes, so memory stays low on small VPSs. Each request folder in `MQL5/Files/AIBridge/` keeps the screenshots, the prompt, each AI's full answer (`answer_*.txt`, first line = the model that answered) and the final `decision.txt`.

## Bridge settings (`config.json`)
| Key | Meaning |
|---|---|
| `bridge_dir` | `""` = auto-detect, or the full path to `.../MQL5/Files/AIBridge` |
| `state_dir` | Points ledger and research archive (default `bridge/state`) |
| `heartbeat_seconds` | How often the bridge writes `control/heartbeat.txt` (15) |
| `web_access.trades` / `.research` | Internet for trade calls / daily research (both on) |
| `web_access.allowed_domains` | Allowlist of web sources (default list in `ai_bridge.py`); `[]` = no allowlist |
| `web_access.gemini_allow_fetch` | Let Gemini open pages, not just search (false: it can't be domain-limited) |
| `prompt.include_own_lessons` | Give each AI its own lessons from its daily review (true) |
| `prompt.feedback_ab` | Own-record feedback on half of the requests, to measure whether it helps (true) |
| `learning.auto_promote` / `max_challengers` / `challenger_min_days` / `challenger_max_days` | Champion/challenger: merge winners automatically (true), 3 at once, 20 days minimum, 60 maximum |
| `research.time_utc` / `.weekdays_only` | When the daily research runs (06:30 UTC, Mon-Fri) |
| `research.include_account_data` | Send balance and deal history to research. Ignored while research has web access. |
| `watchlist.max_symbols` / `.votes_needed` | Watchlist size limit (4) and votes needed to change it (2) |
| `learning.*` | Scoring settings, see `DEFAULT_LEARNING` in `learning.py`. Main ones: `tau_r` (0.04), `commission_atr` (0.05), `commission_price` ({}), `prob_k_atr` (1.5), `weighting` ("equal"), `bench_min_episodes` (100), `promote_min_episodes` (30), `max_probation` (3), `cusum_h` (30), `drought_decisions` (0 = off). `max_risk_mult` is capped at 1.0 in code. |
| `answer_timeout_seconds` | Max time per AI per request (420) |
| `cooldown.*` | Pause after a usage limit: `limit_minutes` 30 (doubling up to `max_minutes` 240), `error_minutes` 5 after `errors_before_pause` 3 failures |
| `providers.<ai>.daily_budget` | Max calls per UTC day (0 = unlimited); beyond it the AI abstains |
| `providers.<ai>.fallback` | Overrides tried once when a call fails, e.g. `{"env": {"OPENAI_API_KEY": "..."}}` or `{"model": "..."}` |
| `providers.<ai>.enabled` / `.model` / `.bin` / `.extra_args` | Per-AI settings. Claude defaults to `opus`; Codex and Gemini use their CLI default. Whatever is configured, the model that actually answered is logged. |

**Upgrading from v3:** update both files. The ledger migrates itself (5 strategies become `unproven`). Old predictions without an answer time are still graded the old way.

**Upgrading from v2:** update **both** the EA and the bridge. The v3 EA needs the v3 bridge's heartbeat. Remove `max_risk_mult`, `lean_factor`, `passivity_cost` and the `drought_*` keys from your old `config.json`, or copy the new `config.example.json`. Leftover keys are ignored, except `max_risk_mult` (capped at 1.0) and `drought_decisions` (a non-zero value switches drought mode back on). The ledger needs no migration.

## Important warnings
- **Gemini CLI + personal Google account no longer works** (Google stopped serving it on 18 Jun 2026). Use a paid Gemini API key, e.g. `"providers": {"gemini": {"env": {"GEMINI_API_KEY": "..."}}}` in `config.json`, or switch to the Antigravity CLI (`agy`).
- **Usage limits:** every 15 minutes × each symbol = **96 requests a day per AI per symbol** (4 symbols = 384), each with 4 images and web search, plus the daily research. Codex and Claude Code use the **same limits as your ChatGPT / Claude plan**, and Gemini CLI has its own daily quota. If you hit limits, use fewer symbols, set `InpTriggerTF` to H1, or set `web_access.trades` to false (research keeps its web access). A quota error is now an abstention, not a penalty.
- **Internet:** the AIs can read web pages. The bigger risk isn't hidden commands but **plausible fake news**: three AIs that find the same planted "BREAKING" story can produce a confident 3-of-3 wrong trade. The allowlist, the ban on account data in prompts, URL logging and the EA's hard limits are there to contain that. Check `ai_bridge.log` for "outside the allowlist" warnings.
- **Keep the CLIs updated** (`sudo npm update -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli`). If one AI always shows `ERROR`, run `python3 ai_bridge.py --test` and read `ai_bridge.log`. Usually it needs a new login or an update.
- **Trading risk:** AI models are not reliable trading signals. Run it on a **demo account in dry-run mode** first. Nothing here is financial advice.
- The EA needs a live or demo chart; it doesn't run in the Strategy Tester.
