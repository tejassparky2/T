# AI TriVote v3 — Neuro-Symbolic Hybrid MT5 System (Single ARM64 VPS Edition)

AI TriVote v3 pairs a **hard-risk-controlled MetaTrader 5 Expert Advisor (`AI_TriVote_EA.mq5`)** with a **zero-dependency Python stdlib Neuro-Symbolic Bridge (`ai_bridge.py`)** designed to run 24/7 on a **single ARM64 VPS** (e.g., Oracle Cloud Always Free Ampere A1, Ubuntu 22.04/24.04 `aarch64`).

> **Important Risk & Epistemic Honesty Notice:** Automated FX and precious-metals trading carries substantial risk of loss. Multi-LLM trading systems do **not** have a proven positive net-of-cost edge out of the box. AI TriVote v3 ships with `InpDryRun = true` (paper/telemetry mode) by default and includes built-in null baselines, Veto Alpha tracking, permutation tests, and an offline walk-forward Quant Lab so you can measure real out-of-sample evidence before risking live capital.

---

## Architecture Overview (v3 Neuro-Symbolic Hybrid)

```
MetaTrader 5 (Hangover Wine on Single ARM64 VPS)
  ├─ Hard MQL5 Portfolio Risk Firewall (daily/weekly/DD circuit breakers,
  │  net USD-cluster cap, XAG 0.5x vol cap, spread vs ATR & hourly median,
  │  Tier-1 news -30/+60 + pre-event de-risk, 4pm fix/rollover/Friday flatten,
  │  price-drift guard, 12h time exit, bridge heartbeat watchdog)
  ├─ Parallel batch dispatch across all watchlist symbols on H1/H4 bar close
  ├─ Numbers-first by default (0 helper charts -> minimal ARM Wine RAM)
  ├─ Atomic exports: M1/M15/H1/H4/D1 OHLCV + MT5 Economic Calendar
  └─ Execution write-back: fill.json (fill price, slippage, commission)
        │
        ▼ (local filesystem: MQL5/Files/AIBridge)
Python v3 Bridge (ai_bridge.py — pure Python 3.10+ stdlib, 0 pip deps)
  ├─ features.py      : Wilder RMA ATR, EMA, RSI(14), ADX(14), 20d EWMA vol
  │                     percentile, Osler round-number levels, UTC session flags,
  │                     deterministic candidates (trend_pullback_v3, osler_round_level_v3),
  │                     null baselines (null_d1_trend, null_random, null_flat)
  ├─ news_pipeline.py : Allowlisted RSS macro feeds (Fed/ECB/BoE/BoJ/BIS/Reuters),
  │                     hidden-HTML & Cyrillic/Greek homoglyph stripping,
  │                     injection redaction, SHA-256 provenance archive, calendar cross-check
  ├─ providers.py     : Direct Official REST APIs by default (OpenAI, Anthropic, Gemini)
  │                     with strict JSON schemas, prompt caching, logprobs, immutable
  │                     model_id logging + optional hardened CLI fallback (codex/claude/agy)
  ├─ learning.py      : Tamper-evident SHA-256 ledger (O(1) incremental state),
  │                     proper dual-stream scoring (HOLD=0, net_R - tau, 3-way Brier skill,
  │                     ECE/Murphy, separate reliability stream), exact M1 answer-time
  │                     grading + fill.json reconciliation, episode & per-AI USD-cluster
  │                     dedup (n_eff), equal weights live + Sleeping-Experts Hedge shadow,
  │                     CUSUM + ADWIN drift alarms, BHY FDR, permutation test & block bootstrap
  ├─ quant_lab.py     : Sealed offline walk-forward evaluator (next-bar-open fills,
  │                     Deflated Sharpe Ratio, MinTRL, CSCV Probability of Backtest Overfitting)
  └─ alerts.py        : Rate-limited Telegram / Discord / webhook operational & drift alerts
```

---

## Quick Start — Single ARM64 VPS (Recommended)

Tested target: **Oracle Cloud Always Free Ampere A1 (`aarch64`, Canonical Ubuntu 22.04 or 24.04 — 4K page kernel)**.

### 1. Run the Single ARM64 VPS Installer

```bash
git clone https://github.com/tejassparky2/T.git ~/T
cd ~/T/gemini_works/AI_TriVote_EA/bridge
bash setup_oracle_arm.sh
```

What `setup_oracle_arm.sh` installs and configures automatically:
- **Chrony NTP** (`<5 ms` clock sync for M1 grading, fix/rollover blackouts, and bridge heartbeat).
- **4 GB swapfile safeguard** automatically created if total RAM `< 8 GB`.
- **Lightweight headless display (`Xvfb` + `openbox`) + localhost-only `x11vnc` (`127.0.0.1:5901`)** — uses ~120 MB RAM instead of heavy XFCE/xrdp and **never opens a public VNC/RDP port**.
- **Hangover** (Wine for ARM64 via FEX) + official `mt5setup.exe`.
- **Template `bridge/.env` (`chmod 600`)** and `bridge/config.json`.
- **Hardened systemd user services** (`mt5-display`, `mt5-wm`, `mt5-vnc`, `mt5`, `ai-bridge` with `MemoryMax=1G`, `~/.local/bin` in `PATH`, and `loginctl enable-linger`).

*(Optional)* If you want CLI subscriptions instead of Direct Official REST APIs, pass `--install-clis` (installs Node 22 + `@openai/codex` + `@anthropic-ai/claude-code` + Google's **`agy` Antigravity CLI** — note that personal `@google/gemini-cli` accounts were deprecated by Google on June 18, 2026).

### 2. Install MetaTrader 5 Over an SSH Tunnel

From your local computer:
```bash
ssh -L 5901:localhost:5901 ubuntu@YOUR_VPS_IP
```
Open RealVNC / TigerVNC to `localhost:5901` (password printed by setup & saved in `~/.vnc/password.txt`), then on the VPS run:
```bash
export DISPLAY=:1 WINEPREFIX=~/.mt5
wineboot -u
WINEDEBUG=wininet wineboot -u
winecfg -v=win11
wine ~/mt5setup.exe
```

Inside MT5 (via VNC):
1. Log in to a **DEMO** broker account first.
2. `Tools -> Options -> Charts -> Max bars in chart = 5000` (keeps Wine ARM RAM lean).
3. Copy `gemini_works/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5` into `~/.mt5/drive_c/Program Files/MetaTrader 5/MQL5/Experts/`, compile in MetaEditor, and attach it to **one** chart.
4. Keep `InpDryRun = true` and `InpSendScreenshots = false` (numbers-first default).
5. Close MT5 cleanly, then hand it to systemd so it auto-restarts on crash or reboot:
   ```bash
   systemctl --user enable --now mt5
   ```

### 3. Configure API Keys & Launch the Bridge

Direct Official REST APIs are the v3 default (`~$10–$20/month` total across OpenAI + Anthropic + Gemini at H1/H4 with prompt caching, strict JSON schemas, immutable `model_id` logging, and logprobs):

```bash
nano ~/T/gemini_works/AI_TriVote_EA/bridge/.env
# Fill OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY
# (optional) TRIVOTE_TELEGRAM_BOT_TOKEN, TRIVOTE_TELEGRAM_CHAT_ID
```

Verify connectivity and launch:
```bash
cd ~/T/gemini_works/AI_TriVote_EA/bridge
python3 ai_bridge.py --check
python3 ai_bridge.py --test
systemctl --user enable --now ai-bridge
journalctl --user -u ai-bridge -f
```

---

## Bridge CLI Commands

| Command | Purpose |
|---|---|
| `python3 ai_bridge.py --check` | Check API keys (or CLI binaries) and MT5 `AIBridge` path |
| `python3 ai_bridge.py --test` | Strict-schema connectivity canary across all enabled providers |
| `python3 ai_bridge.py --scores` | Proper dual-stream scoreboard (`n_eff`, `mu_post`, 3-way `BSS`, `ECE`, skew, uptime, CUSUM/bench alarms), strategies & watchlist |
| `python3 ai_bridge.py --ab-report` | Scientific A/B benchmark: Quant-Only vs Hybrid Judge (**Veto Alpha**), Direct Vote, Vision A/B, Null Baselines (`null_d1_trend`, `null_random`, `null_flat`) with 95% day-block bootstrap CIs, pairwise error correlation, and within-bar permutation test |
| `python3 ai_bridge.py --lab-run` | Run sealed offline walk-forward Quant Lab (`DSR`, `MinTRL`, `CSCV PBO`) on exported `market/*_H1.csv` |
| `python3 ai_bridge.py --research-now` | Trigger daily macro research brief & offline lab evaluation immediately |
| `python3 ai_bridge.py --verify` | Verify SHA-256 tamper-evident hash chain of `state/points.jsonl` |

---

## Key v3 Engineering & Risk Controls

1. **Neuro-Symbolic Hybrid (`mode: "hybrid_judge"`):** Deterministic quant templates (`trend_pullback_v3`, `osler_round_level_v3`) propose setups with explicit geometry; three independent LLM judges see **zero scoreboard**, **zero drought prompts**, **zero open positions**, and **zero account balance**, and output calibrated 3-way probabilities `(p_up, p_down, p_neither)` plus `APPROVE` / `HALF_SIZE` / `VETO`. Direct 2-of-3 equal-weighted vote and null baselines run in parallel shadow streams for apples-to-apples evaluation.
2. **Hard MQL5 Portfolio Risk Firewall (non-negotiable in EA code):**
   - Base risk `0.35%` of `min(balance, equity)` using `SYMBOL_TRADE_TICK_VALUE_LOSS` and dynamic `VolDigits(step)` — **never silently floors up to `min_lot` if that blows up risk `>1.5x`**.
   - Daily `-2%` and weekly `-5%` UTC equity circuit breakers; `-5%` peak-to-trough DD halves risk; `-10%` DD forces paper halt (persisted to `control/risk_state.txt`); 6 consecutive losing deals halves size.
   - Net same-direction USD-cluster exposure cap (`1.5x` base risk), total open risk cap (`2.0%`), Silver (`XAG`) `0.5x` risk tier.
   - Spread guard (`> 0.12*ATR` or `> 2.0x` hourly median), WM/R 4pm fix & 3pm expiry blackout (`±5m`, wider at month-end), 21:50–22:15 UTC rollover & Tokyo-open blackout, Friday `>=18:00` UTC no new entries & `>=20:00` UTC flatten, Tier-1 news (`-30/+60m` + 15m pre-event de-risking), `0.30*ATR` price-drift guard, 12h time exit matching the grading horizon, and bridge heartbeat watchdog (`180s`).
3. **Proper Evaluation & Drift Detection:**
   - **HOLD = 0.0** (no perverse HOLD penalty or drought mode); trades scored on `net_R - tau` using exact **M1 bars strictly after answer/fill time** plus EA `fill.json` write-back.
   - Errors/429s/timeouts go to a separate **reliability stream** (abstentions, never forecasting penalties).
   - **Equal weights live** (avoiding small-sample weight-chasing noise), with **Sleeping-Experts Fixed-Share Hedge** tracked in shadow; risk multiplier capped downward-only (`<= 1.0`) until `n_eff >= 200` and `P(mu > 0) >= 0.95`.
   - **Episode & per-AI USD-cluster deduplication (`n_eff`)**, `model_id` version partitioning, **CUSUM + ADWIN** drift detection, and **Benjamini–Hochberg–Yekutieli (BHY) FDR** strategy promotion control.
4. **Prompt-Injection & Security Hardening:**
   - No private account data (`deals.csv`, balance, equity) is ever sent to LLMs.
   - External news is fetched only from allowlisted institutional RSS feeds, stripped of hidden HTML/zero-width/homoglyph characters, redacted for prompt-injection phrases, SHA-256 archived, and cross-checked against the MT5 economic calendar (uncorroborated news halves sizing; 3/3 news-citing flip triggers an alert).
   - Optional CLI fallback runs in an isolated temp dir, pipes prompts over `stdin` (never `argv`), disables tools (`--tools ""`) when no images are attached, kills entire process groups on timeout, and never parses non-zero stderr/stdout echoes.

---

## Alternative Deployment Scripts

- **Single ARM64 VPS (Docker + Box64 option):** `bash bridge/setup_docker_arm.sh`
- **Single x86_64 Ubuntu VPS:** `bash bridge/setup_ubuntu.sh`
- **Optional Split ARM + x86 Micro:** `bridge/split/setup_mt5_x86_micro.sh` + `bridge/split/setup_ai_arm.sh`

---

## Running the Test Suite

```bash
cd AI_TriVote_EA/bridge
python3 -m unittest discover -s tests -v
```
