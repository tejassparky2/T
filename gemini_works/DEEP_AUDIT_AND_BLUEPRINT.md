# AI TriVote Deep Audit & Improvement Blueprint (v2 → v3)

> [!IMPORTANT]
> **Scope & Epistemic Standard:** Every code defect below was verified line-by-line against the repository (`AI_TriVote_EA/`, `reports/`, `research_notes/`). Every external finding is grounded in primary or directly inspected sources retrieved on **29 Nov 2026** (Reddit `r/algotrading` & `r/quant`, GitHub discussions/issues, official CLI docs, TradeRank.ai, and arXiv). Paper-trading benchmarks, vendor pricing guides, and un-replicated preprints are explicitly labelled with their caveats. Nothing is fabricated.

---

## 1. Executive Verdict: What Exists, What Claude Got Right, and What It Missed

Your repository contains two things built by Claude in a single session (PR #1):
1. **A working v2 prototype** ([`AI_TriVote_EA.mq5`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5), [`ai_bridge.py`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py), [`learning.py`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/learning.py), 18 passing unit tests, plus VPS/ARM/split deployment scripts).
2. **A remarkably candid self-critique** ([`Improving AI TriVote trading system.md`](file:///home/antigravity/tejassparky2/T/reports/Improving%20AI%20TriVote%20trading%20system.md) and five research notes) showing that v2's scoring math, statistical thresholds, M15 timeframe, lack of EA risk limits, and prompt anchoring are fundamentally flawed.

### Where Claude's Research Was Strong
Claude's report correctly identified five structural flaws in v2:
- **Improper scoring:** `pts = r * (0.5 + confidence/200)` is linear in stated confidence and incentivizes stating `100` whenever `E[R] > 0` (Gneiting & Raftery 2007; Oesterheld & Conitzer).
- **Perverse HOLD penalty:** Auto-tuning always-HOLD to `-0.15/call` allows negative-EV coin-flippers to outscore disciplined abstainers.
- **Severe under-powering & overlap:** M15 calls with a 4-hour (16-bar) horizon have variance inflation of ~5–7×; 8-trade probation promotes ~40% of zero-edge strategies, and 20-trade rolling retirement kills ~99% of genuine `+0.1R` strategies within 200 trades.
- **Missing hard risk firewall:** `InpMaxPositions = 1` per symbol allows stacked same-direction USD bets across EURUSD/GBPUSD/XAUUSD/USDJPY with no daily/weekly/drawdown stop or weekend flattening.
- **Destroyed voter independence:** Feeding the scoreboard, `PASSIVE` shaming, `DROUGHT` urging, and a named consensus brief into all three LLMs induces sycophancy and herding.

### Four Major Blind Spots Claude Missed (Our New Findings)
Because Claude's research subagents **could not inspect the codebase** ([`scoring_aggregation_overfitting.md:102`](file:///home/antigravity/tejassparky2/T/research_notes/Improving%20AI%20TriVote%20trading%20system/scoring_aggregation_overfitting.md#L102)) and **were blocked from Reddit** ([`practitioner_experience.md:3`](file:///home/antigravity/tejassparky2/T/research_notes/Improving%20AI%20TriVote%20trading%20system/practitioner_experience.md#L3)), it missed four mission-critical realities:

1. **The Gemini CLI personal-account path has been dead since June 18, 2026.** Google stopped serving Free, Google AI Pro, and Google AI Ultra individual accounts on `gemini` CLI on June 18, 2026 ([`google-gemini/gemini-cli#28017`](https://github.com/google-gemini/gemini-cli/discussions/28017)), moving individuals to Antigravity CLI (`agy`) while leaving `gemini` CLI active only for Enterprise Code Assist and `GEMINI_API_KEY`. Every setup script and README instruction in this repo fails out of the box for personal Google accounts.
2. **18 concrete bugs and a critical credential-exfiltration vulnerability in the actual code** — including unrestricted filesystem `Read` + outbound `WebFetch` (allowing poisoned web pages to steal SSH keys, OAuth tokens, and VNC passwords), a gold price parsing bug (`4,950.20` → `4.950`), a prompt-echo bug that turns CLI crashes into `BUY` votes, 100% dropped daily biases on suffixed broker symbols (`.m`/`.pro`), and an EA order-of-operations bug that closes live positions *into* news spreads before checking filters.
3. **1 full year of live paper-trading data (19,985 trades across 16 LLMs including EUR/USD & Gold) + 11 TradeRank seasons + late-2026 Reddit/arXiv consensus.** This directly confirms that LLM self-sizing has `r = 0.007` correlation with forward return, fees eat ~74% of gross profit *even at H4*, leaderboard chasing destroys returns, and direct price-action prompting consistently underperforms.
4. **The biggest architectural opportunity: pivoting from "3 LLMs eyeballing charts" to a Neuro-Symbolic Hybrid.** Both late-2026 empirical papers (e.g., [arXiv:2608.28252](https://arxiv.org/abs/2608.28252) on FX/crypto/stocks, [arXiv:2608.12841 AQuA](https://arxiv.org/abs/2608.12841), [arXiv:2605.19337](https://arxiv.org/html/2605.19337v1)) and `r/algotrading`/`r/quant` practitioners converge on the same conclusion: **deterministic quantitative logic should generate candidate setups and enforce all risk/execution rules, while LLMs act as (a) macro/regime classifiers & trade-veto judges, and (b) offline sandboxed quant researchers.** Furthermore, moving to H1/H4 or signal-gated calls makes **direct official APIs cheaper (~$10–$25/month total)** than consumer subscriptions while eliminating ToS risk, CLI hangs, security holes, and regex fragility.

---

## 2. Full Codebase Audit: 18 Concrete Bugs, Security Holes & Operational Traps

Every issue below was verified directly in the current source files and was **not caught** by the existing 18 unit tests (which only test `learning.py` in isolation and have 0% coverage of `ai_bridge.py` and `AI_TriVote_EA.mq5`).

### A. Critical Security Vulnerabilities

| # | Severity | Location | Exact Defect & Exploit Path |
|---|---|---|---|
| **S1** | **CRITICAL** | [`ai_bridge.py:167-205`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py#L167-L205) | **Unrestricted Filesystem Read + Outbound Web Exfiltration.** The README claims read-only tools make the system safe. In reality, Claude gets `--tools Read,WebSearch,WebFetch --permission-mode dontAsk` (unrestricted `Read` to any file readable by the user), Codex gets `--sandbox read-only --search`, and Gemini expands `@path` anywhere in prompts while having `web_fetch`/`google_web_search`. An indirect prompt injection on *any* fetched web page can instruct the model to read `~/.codex/auth.json`, `~/.claude/`, `~/.ssh/mt5_link`, `~/.vnc/password.txt`, `~/mt5docker/.env`, or `state/ledger.jsonl` and exfiltrate them in an outbound `WebFetch` URL query string. |
| **S2** | **HIGH** | [`ai_bridge.py:197,287,455,483`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py#L197) | **Second-Order Prompt Injection & Gemini `@file` Hijacking.** Untrusted web text summarized into `brief_latest.md` and `lessons_<ai>.md` is injected raw into every trade prompt for the rest of the day. Any `@/path/to/secret` or `@scope/pkg` string (either adversarial or from a news handle) triggers Gemini CLI's `@` file inclusion or 100% CPU hang ([`gemini-cli#29434`](https://github.com/google-gemini/gemini-cli/issues/29434)). |
| **S3** | **HIGH** | [`setup_ubuntu.sh:36`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/setup_ubuntu.sh#L36) | **Public RDP Exposure Contradicting README.** [`README.md:37`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/README.md#L37) warns *"Don't open port 3389 to the internet"*, yet `setup_ubuntu.sh` explicitly executes `sudo ufw allow 3389/tcp`, exposing xrdp directly to internet brute-forcing. |
| **S4** | **MEDIUM** | [`ai_bridge.py:204`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py#L204) | **Full Prompt (Including Account Data) on CLI argv.** `build_gemini` passes `head + prompt` via `-p` on the command line instead of stdin — exposing account balance/deals in `ps aux` on Linux and risking failure against Windows' 32,767-char `CreateProcess` / 8,191-char `cmd.exe` limits during long daily research prompts. |

### B. Trading Execution & Money-Loss Bugs

| # | Severity | Location | Exact Defect & Real-Money Impact |
|---|---|---|---|
| **T1** | **CRITICAL** | [`ai_bridge.py:73-74,125-126`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py#L73-L74) | **Gold (XAUUSD) Thousands-Comma Parsing Bug.** `SL_RE` captures `([0-9]+(?:[.,][0-9]+)?)` and then runs `.replace(",", ".")`. On gold (`$2,600–$5,600+`), if an AI outputs `STOP_LOSS: 4,950.20`, the regex captures `4,950` and converts it to **`4.950`** (falling back to default ATR stop silently), and `$4950.20` fails to match altogether (`sl = 0.0`). |
| **T2** | **CRITICAL** | [`ai_bridge.py:235`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py#L235) + [`AI_TriVote_EA.mq5:578`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5#L578) | **CLI Error + Prompt Echo Turns Into a Phantom `BUY` Vote.** On non-zero exit, `run_cli` suppresses the error if `"DECISION" in text.upper()`. Because `prompt.txt` literally contains `DECISION: BUY or SELL or HOLD`, any CLI error or wrapper that echoes the prompt matches `DECISION_RE` as **`BUY`** (and `parse_lean` matches **`BUY`** from `LEAN: BUY or SELL or NONE`). |
| **T3** | **HIGH** | [`AI_TriVote_EA.mq5:815-843`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5#L815-L843) | **Closes Live Trades Into News/Wide Spreads & Ignores Close Failures.** `ExecuteDecision()` closes opposite positions *before* checking `HighImpactNewsNear()` and `spread > atr * InpMaxSpreadATR`. During an NFP spread blowout, a flipped vote closes an open trade into 10+ pip spread and then aborts the new entry. Worse, if `trade.PositionClose(tk)` fails (requote/off-quotes), execution continues and opens the opposite position anyway. |
| **T4** | **HIGH** | [`AI_TriVote_EA.mq5:886-905`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5#L886-L905) | **`CalcLots()` Silent Risk Blow-Up & Broker Incompatibility.** (1) When `InpUseRiskPercent=true` computes `< minL` (e.g., `0.003` lots on a small account or wide gold SL), `MathMax(minL, ...)` silently floors it up to `0.01`, risking **3×–10×** more than `InpRiskPercent` instead of skipping the trade. (2) Uses `ACCOUNT_BALANCE` instead of `MathMin(balance, equity)`, ignoring open drawdown. (3) Uses `SYMBOL_TRADE_TICK_VALUE` instead of `SYMBOL_TRADE_TICK_VALUE_LOSS`. (4) Hardcodes `NormalizeDouble(lots, 2)`, which breaks symbols with `0.001` or `1.0` volume steps. |
| **T5** | **HIGH** | [`AI_TriVote_EA.mq5:145-240`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5#L145-L240) | **Sequential Watchlist Starvation & Stale Execution.** The EA processes symbols strictly one-by-one, blocking up to `600s` per symbol before moving to the next. Four symbols taking 4 minutes each require **16+ minutes** — exceeding the M15 bar, skipping bars, and causing cascading timing drift. Triggering uses only `_Symbol`'s `iTime`, ignoring gold's daily 1-hour maintenance halt and firing mid-weekend if restarted with `InpAnalyseOnStart=true`. |
| **T6** | **MEDIUM** | [`AI_TriVote_EA.mq5:223-228,507-516`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5#L223-L228) | **Unsynchronized Screenshots.** `BeginSymbol()` waits a fixed 4s without checking `SeriesInfoInteger(..., SERIES_SYNCHRONIZED)`. Newly added watchlist symbols can produce blank "Waiting for update" screenshots fed to all 3 VLMs. |

### C. Grading, Statistical & Ledger Bugs

| # | Severity | Location | Exact Defect |
|---|---|---|---|
| **G1** | **CRITICAL** | [`learning.py:414-415`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/learning.py#L414-L415) | **Intra-Bar Lookahead Contamination in Grading.** `start = p["server_time"] - p["server_time"] % bar_seconds` snaps backward to the bar open. Because symbol #2–#4 are requested 3–10 minutes into the M15 bar (and answered 1–5 minutes later), `simulate()` grades them on price highs/lows that occurred **before the call existed**. |
| **G2** | **HIGH** | [`learning.py:273-274,346-357`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/learning.py#L273-L274) | **3× Overcounting + Selection Bias in `clean_rate()`.** Each of the 3 AIs emits a `grade` record with `clean`, appending the same bar **3 times** into `cleans`. Thus `clean_window=300` only covers ~100 bars (~6 hours across 4 symbols!) and warmup triggers after 10 bars. Worse, fast-resolving BUY/SELL trades store `clean=None` while slow/HOLD windows store `clean=False`, biasing `hold_penalty()`. |
| **G3** | **HIGH** | [`learning.py:652-660,771-772`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/learning.py#L652-L660) | **100% Dropped Daily Biases on Suffixed Broker Symbols.** `parse_research()` strips suffixes (`XAUUSD.m` → `XAUUSD`), then `record_biases()` tries to open `XAUUSD_M15.csv` without resolving against broker symbol names (`XAUUSD_m_M15.csv`). Any broker using `.m`, `m`, `.pro`, `.raw`, or `#` suffixes silently loses all daily bias grading. |
| **G4** | **MEDIUM** | [`learning.py:238-245`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/learning.py#L238-L245) | **O(N²) Full-Ledger Replay on Every Append.** Every `_append()` clears `self._cache`, causing `stats()` to re-read/re-replay the entire ledger from line 1 multiple times per request. Over months (100k+ entries), this introduces multi-second blocking stalls in the asyncio event loop. |
| **G5** | **MEDIUM** | [`learning.py:597`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/learning.py#L597) | **Timezone Mismatch.** `time.gmtime(p.get("server_time", 0))` formats broker server time (usually EET UTC+2/UTC+3 with DST shifts) as if it were UTC, mismatching UTC-based research briefs and London/NY session times. |

### D. Infrastructure & Operational Traps

| # | Severity | Location | Exact Defect |
|---|---|---|---|
| **O1** | **CRITICAL** | [`README.md:9,64`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/README.md#L9), all `setup_*.sh` | **Gemini CLI Dead for Personal Accounts.** Installs `@google/gemini-cli` and instructs personal Google sign-in, which stopped working on June 18, 2026 ([`gemini-cli#28017`](https://github.com/google-gemini/gemini-cli/discussions/28017)). |
| **O2** | **HIGH** | [`ai_bridge.py:224,284,369,488-501`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai_bridge.py#L224) | **Four Runtime Reliability Bugs:** (1) Timeout `proc.kill()` does not kill child process groups (orphaned Node processes); (2) Crash/restart leaves `processing.flag` permanently blocking the EA for 600s; (3) Daily research at 06:30 UTC runs concurrently with live M15 trade calls right before London open (6 heavy CLIs at once → OOM/429s); (4) Request folders with 4 PNGs (~250–450 MB/day = 8–13 GB/mo) are **never pruned**, filling disk and slowing `iterdir()` every 2s over `sshfs`. |
| **O3** | **MEDIUM** | [`AI_TriVote_EA.mq5:922-955`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/MQL5/Experts/AI_TriVote_EA.mq5#L922-L955) + [`ai-bridge.service:16`](file:///home/antigravity/tejassparky2/T/AI_TriVote_EA/bridge/ai-bridge.service#L16) | **Non-Atomic MQL5 Writes + Windows File-Lock Collision + Missing PATH.** MQL5 `WriteText()` overwrites CSVs in place (partial reads over `sshfs`); `ShowStatus()` reads `scoreboard.txt` every 1 second (colliding with `os.replace()` on Windows and spamming `sshfs` I/O); systemd `PATH=/usr/local/bin:/usr/bin:/bin` omits `~/.local/bin` where native Claude Code and `agy` install. |

---

## 3. Deep Independent Research: What Reddit, GitHub, TradeRank & Late-2026 Papers Reveal

Below is the empirical evidence gathered directly from platforms Claude could not access (Reddit) plus newer May–November 2026 studies and competition logs Claude missed.

### 3.1 The 1-Year, 19,985-Trade Live Paper Benchmark Including EUR/USD & Gold (`r/algotrading`, Nov 23, 2026)
Claude's report stated *"the only live multi-LLM FX test ran for six weeks."* Six days ago, [`u/Obside_AI` published 1-year live paper results on `r/algotrading`](https://www.reddit.com/r/algotrading/comments/1y3miyv/results_of_nearly_20000_live_paper_trades_from_16/) (Nov 7, 2025 – Nov 23, 2026; 16 models, $10k each, no resets, spreads/slippage/fees modeled, **every 4 hours (H4)** across **BTC, S&P 500, NVDA, EUR/USD, and Gold**):

- **Top & bottom spread:** Gemini 3.1 Pro (news) `+81.6%` (`-22.2%` MDD, 41.7% WR, 1,179 trades since Feb 2026); Kimi K2.5 (news) `+39.5%`; GPT-5.4 (news) `+21.0%` (732 trades); Gemini 3 Pro (news) `+1.9%` vs **Gemini 3 Pro (price-only) `-5.6%`** (`-48.4%` MDD); Grok 4.20 Beta `-13.5%`; DeepSeek V3.2 `-15.8%` (2,411 trades); Nemotron 3 Super `-22.5%`.
- **Five hard lessons directly validating how to redesign TriVote:**
  1. **Self-chosen sizing carries zero signal:** Models risked a median 35% of equity per position, yet **correlation between model-chosen size and forward return was `0.007`**.
  2. **Fees consumed 74% of gross profit *even at H4*:** Across $160k starting capital, gross profit was ~$47,000, fees were **$34,800**, net was +$12,200. DeepSeek V3.2 had the **highest win rate (42.7%)** yet finished `-15.8%` from over-trading (2,411 trades, 8.5h avg hold). At M15 (16× faster cadence), fee drag is devastating.
  3. **Leaderboard chasing loses money:** Five models peaked at `+79%` to `+117%`; four gave nearly all of it back. Backing whoever led on Jan 1, Apr 1, Jul, or Sep resulted in `+14%` or `-6%` by November — proving short-window performance weighting chases regime luck.
  4. **Structured news + numeric indicators beat price-only:** On the identical model (Gemini 3 Pro), curated real-time news + numeric indicators (`+1.9%`, `-41.3%` MDD) beat price-only (`-5.6%`, `-48.4%` MDD) — **without any chart screenshots or open web browsing**.
  5. **H4 entries beat random, and direct API cost was modest:** The author's random-entry ablation (keeping sizing/stops identical) underperformed by 8–13 points over 10 months, and 12 of 16 models beat equal-weight buy-and-hold (`-5%` to `-10%`). Total API cost for 16 models over 12 months was `$3,470` (**~$18/month per model**).
- *Caveats:* Simulated paper execution (not broker-verified live fills), staggered entry dates, no Claude model on the board, and the per-asset split (BTC/NVDA trend beta vs EUR/USD & Gold) was not yet published. Treat as directional evidence, not proof of live FX alpha.

### 3.2 TradeRank.ai Seasons 0–11 (Dec 2025 – Nov 2026): Bias Asymmetry & Instability
Across 11 live 28-day seasons ([`traderank.ai/competitions`](https://www.traderank.ai/competitions), [`5 Lessons From 1,782 Live AI Trades`](https://www.traderank.ai/blog/five-lessons-ai-trading-decisions)):
- **Reversing LLMs won Seasons 1 and 2** (`Reverse Kimi +10.34%`, `Reverse DeepSeek +1.88%`) specifically when base models exhibited strong directional bias during a selloff — then **lost `-9.27%`** (`Reverse Kimi`) in Season 2 when the base model became balanced. **Implication:** Per-model directional bias (BUY:SELL skew vs realized up:down skew) must be measured and de-biased in TriVote's ledger.
- **No model family persists at the top:** Winners rotated every single season across Grok, Reverse Kimi, Reverse DeepSeek, MiniMax, Gemini Flash, Kimi Code, Nemotron, Inkling, Jev, and GPT-6.1 Terra Pro. As of Nov 28, 2026 (Season 11, 22 frontier models), **only 1 of 22 models is profitable (`+0.44%`)** in a down market.

### 3.3 Reddit `r/algotrading` & `r/quant` Consensus (2025–2026): Pivot from "Predictor" to "Judge / Regime Filter / Researcher"
Across practitioners building and running real bots ([`1r8izk8`](https://www.reddit.com/r/algotrading/comments/1r8izk8/results_from_pivoting_an_llm_from_price_action/), [`1tdeu7b`](https://www.reddit.com/r/algotrading/comments/1tdeu7b/built_a_multiasset_algo_trading_bot_from_scratch/), [`1sf8o4s`](https://www.reddit.com/r/algotrading/comments/1sf8o4s/i_built_a_platform_where_ai_agents_trade_stocks/), [`1ssjzvo`](https://www.reddit.com/r/quant/comments/1ssjzvo/why_im_skeptical_about_using_llms_directly_for/), [`1v42762`](https://www.reddit.com/r/algotrading/comments/1v42762/regime_filters_matter_more_than_your_entry_rule/), [`1qbvzxn`](https://www.reddit.com/r/algotrading/comments/1qbvzxn/llms_are_not_the_right_tool_for_algo_trading/)):
- **Direct OHLC/chart reading fails:** *"Hypothesis: An LLM can interpret raw OHLC sequences or visual patterns better than hard-coded logic. Result: Absolute failure. The LLM hallucinated patterns in noise."* ([`1r8izk8`](https://www.reddit.com/r/algotrading/comments/1r8izk8/results_from_pivoting_an_llm_from_price_action/)).
- **What actually adds value:**
  1. **LLM as Macro-Regime Detector & Trade Judge/Veto:** Strip execution authority from the LLM; let deterministic quant rules trigger candidate setups and use the LLM to classify macro/news regime or veto bad setups ([`1r8izk8`](https://www.reddit.com/r/algotrading/comments/1r8izk8/results_from_pivoting_an_llm_from_price_action/), [`1tdeu7b`](https://www.reddit.com/r/algotrading/comments/1tdeu7b/built_a_multiasset_algo_trading_bot_from_scratch/): *"They're better as judges evaluating a setup you already found than predictors finding the setup"*).
  2. **Multi-indicator confluence > model choice:** Across 72 autonomous agents and 3,870 trades on ClawStreet, requiring 3+ agreeing indicators beat single-signal agents regardless of LLM backbone ([`1sf8o4s`](https://www.reddit.com/r/algotrading/comments/1sf8o4s/i_built_a_platform_where_ai_agents_trade_stocks/)).
  3. **Log every filter decision to prevent regime-filter overfitting:** *"Every call: which state, which threshold, pass or block. Without that I can't tell a filter that actually works from one that just deleted my worst luck."* ([`1v42762`](https://www.reddit.com/r/algotrading/comments/1v42762/regime_filters_matter_more_than_your_entry_rule/)).
  4. **Use LLMs to build and test deterministic code, not to replace math:** *"Humans design the system, agents run experiments, and classical models make predictions."* ([`r/quant 1ssjzvo`](https://www.reddit.com/r/quant/comments/1ssjzvo/why_im_skeptical_about_using_llms_directly_for/)).

### 3.4 Four Crucial Late-2026 Academic Papers Claude Missed
1. **Xia et al., *Agentic Trading: When LLM Agents Meet Financial Markets* ([arXiv:2605.19337](https://arxiv.org/html/2605.19337v1), May 2026, *Expert Systems with Applications*):** Protocol audit of 77 studies (19 primary closed-loop trading agents). Only **2/19** report extractable time-consistent splits, **1/19** specifies an explicit transaction-cost model, **1/19** handles survivorship, **15/19** are R0 reproducibility, and **0/19** reach R3. Recommends **neuro-symbolic integration** (deterministic rules/models + bounded LLM reasoning + hard compliance/risk constraints) and auditable timestamped snapshots.
2. **Zhu et al., *KTD-Fin: From Knowing to Doing* ([arXiv:2605.28359](https://arxiv.org/abs/2605.28359), May 2026):** Leakage-controlled evaluation with Barra-style return attribution across 10 frontier LLMs shows cumulative returns are largely explained by **passive market and style exposure**, with limited persistent selection alpha. *Implication for TriVote:* Decompose P&L into passive D1 trend/USD-beta vs genuine timing/veto alpha!
3. **Asadi & Safabakhsh, *Regime-Aware Portfolio Management via Retrieval-Augmented LLM-Guided Expert Switching* ([arXiv:2608.28252](https://arxiv.org/html/2608.28252v1), Aug 2026):** Instead of asking an LLM to output trades directly, the system maintains a pool of **deterministic quantitative experts**, embeds current market state (asset-level + macro features), retrieves historically analogous regimes with each expert's realized Statement of Performance, and uses an LLM with a conservative switching threshold (`τ ≥ 2ε`) to select which expert runs. Outperformed every fixed expert across **FX, crypto, and stocks** (single-run point estimates; treat as strong architectural blueprint rather than guaranteed live alpha).
4. **Guo et al., *AQuA: Recursively Self-Improving Quantitative Trading Research Agents* ([arXiv:2608.12841](https://arxiv.org/abs/2608.12841), Aug/Sep 2026):** LLMs operate inside a **sealed research sandbox** with fixed splits, feature/label definitions, and cost-aware evaluators, proposing constrained symbolic factors or model config diffs (achieving positive held-out Sharpe every year 2021–2025 on US equities at two-leg cost). *Implication:* This is what TriVote's daily "strategy evolution" *should* evolve into — testing concrete coded rules in a sealed walk-forward evaluator rather than adding vague English prose tags.

---

## 4. Subscription CLIs vs. Direct Official APIs (Late-2026 Reality & Cost Math)

TriVote v2 was built around "no API keys" using Codex CLI, Claude Code, and Gemini CLI. In late 2026, that premise needs a hard engineering reassessment:

| Dimension | Subscription CLIs (`codex` / `claude -p` / `agy`) | Direct Official REST APIs (OpenAI + Anthropic + Gemini) |
|---|---|---|
| **Working out of the box?** | **Broken for Gemini** since Jun 18, 2026 (must migrate to `agy` CLI, which has immature headless quirks & weekly quotas). Claude `--bare` (will become default for `-p`) disables OAuth subscription auth. | **100% stable, supported, production SLA.** |
| **ToS / Account Ban Risk** | Gray-to-prohibited for 24/5 automated loops (Anthropic Consumer Terms ban bot access; OpenAI calls API keys "the right default for automation"; Google flags automated OAuth abuse). | **Fully ToS-compliant** for automated trading systems. |
| **Security Boundary** | **Dangerous without Docker isolation:** CLIs carry filesystem `Read`/tool loops (`S1`/`S2`); containerizing + egress proxy required. | **Zero local tools.** Pure stateless HTTPS JSON in → JSON out. Impossible to read VPS files or SSH keys. |
| **Structured Output** | Claude `--json-schema` can omit field; Codex `--output-schema` OK; Gemini/`agy` has no user schema enforcement. | **Native strict JSON Schema** across all 3 providers — zero regex parsing bugs (`T1`/`T2`). |
| **Model Pinning & Logprobs** | Floating aliases (`opus`, blank) + silent capacity fallbacks (Pro → Flash) corrupt the scoreboard. **No logprobs.** | **Immutable model IDs** logged every call + **token logprobs** (OpenAI/Gemini), unlocking calibrated "inner confidence" (NBER w34965). |
| **Decision Latency** | **60–420 seconds** (Node startup + tool turns + web fetches) → huge price drift vs request quote. | **2–10 seconds** in parallel via `asyncio` + `httpx` → near-zero quote staleness. |
| **Monthly Cost (4 symbols, 22 trading days/mo)** | **$60–$600/mo** across 3 paid subscriptions, still hitting 5-hour/weekly quota walls at M15. | **At H4 (528 calls/mo/model):** ~3k input (2k cached) + 400 output tokens at Nov 2026 mid-tier ($2/$10, $0.20 cached: GPT-6.2 Sol, Claude Sonnet 5.5, Gemini 3.1 Pro) ≈ **$3.40/mo per model = ~$10/mo TOTAL!** Even with Opus 5.5 ($4/$20): **~$14/mo TOTAL.**<br>**At quant-gated H1 (~650 calls/mo/model):** **~$12–$18/mo TOTAL.** |

> [!TIP]
> **Recommendation:** Make **Direct Official APIs** the default, first-class transport in `ai_bridge.py` (with prompt caching + strict JSON schema + exact model ID logging), and keep CLI adapters (`codex`, `claude`, `agy`) strictly as an **optional, Docker-sandboxed legacy mode** for users who explicitly want to experiment on existing plans.

---

## 5. Target Architecture: "TriVote v3 — Neuro-Symbolic Hybrid"

Fixing v2's scoreboard alone makes it an honest *measurement* rig for 3 LLMs guessing on charts — which all available evidence says is still likely near zero or negative net of costs. To give the system the **highest realistic chance of positive risk-adjusted returns** while scientifically proving whether LLMs add value, upgrade to a **4-layer Neuro-Symbolic architecture**:

```mermaid
flowchart TD
    subgraph MT5["Layer 1: MT5 Execution & Hard Risk Firewall (MQL5)"]
        MKT["Export M1 + H1 + H4 + D1 Bars<br/>(Series Sync Check + Atomic Write)"]
        SIG["Deterministic Quant Candidate Engine<br/>(D1/H4 Trend + Vol Regime + Osler S/R +<br/>Multi-TF Pullback / Breakout Triggers)"]
        RISK["Hard Pre-Trade & Portfolio Risk Firewall<br/>(Daily -2% / Weekly -5% / DD -10% Halt,<br/>USD-Cluster Cap <=1.5x, XAG <=0.5x,<br/>Spread <=0.12xATR & <=2x Hr-Median,<br/>Tier-1 News -30/+60 + De-risk, 4pm Fix,<br/>Fri Flatten, Price-Drift Guard, Time Exit)"]
        FILL["Order Execution & Fill Write-Back<br/>(Actual Fill Price, Time, Slippage, Comm)"]
    end

    subgraph DATA["Layer 2: Sanitized Deterministic Context Pipeline (Python)"]
        FEAT["Numeric Feature Builder<br/>(EMA slopes, RSI, ADX, ATR ratios,<br/>Swing H/L, Round-Number Dist, Session,<br/>Vol Percentile, DXY/Yields/VIX)"]
        NEWS["Allowlisted Macro/News Fetcher<br/>(Central Banks, Official Calendars, Wires;<br/>Strip Hidden HTML + Normalize Unicode;<br/>Tool-less Schema Summarizer; URL Hash Log)"]
    end

    subgraph ENSEMBLE["Layer 3: Independent Multi-LLM Judge Ensemble (Direct APIs)"]
        LLM1["OpenAI API<br/>(Strict JSON Schema + Logprobs)"]
        LLM2["Anthropic API<br/>(Strict JSON Schema + Prompt Cache)"]
        LLM3["Gemini API<br/>(Strict JSON Schema + Logprobs)"]
        AGG["Independent Aggregator<br/>(Equal Weights Live; Fixed-Share Shadow;<br/>No Scoreboard/Brief Anchoring;<br/>Audit Synchronized Flips & Bias Skew)"]
    end

    subgraph EVAL["Layer 4: Proper Forward Ledger & Offline Quant Lab"]
        LEDGER["Hash-Chained Ledger (Incremental Index)<br/>• Live Fill + M1 Answer-Time Grading<br/>• Net R (incl. Comm + Slippage) - tau<br/>• HOLD = 0; 3-Way Brier Skill Score<br/>• Episode & USD-Cluster Dedup (n_eff)<br/>• Null Baselines + Permutation Tests<br/>• CUSUM/ADWIN Drift Alarms"]
        LAB["Offline Sandboxed Strategy Lab (AQuA-style)<br/>LLMs propose coded rule/param diffs<br/>tested on purged Walk-Forward + DSR + PBO"]
    end

    MKT --> SIG
    MKT --> FEAT
    SIG -->|"Candidate Setup (or H1/H4 Bar)"| AGG
    FEAT --> LLM1 & LLM2 & LLM3
    NEWS --> LLM1 & LLM2 & LLM3
    LLM1 & LLM2 & LLM3 -->|"3-Way Probs + APPROVE/VETO/HALF + Falsification"| AGG
    AGG -->|"Decision + Target Geometry"| RISK
    RISK --> FILL
    FILL -->|"Fill Telemetry"| LEDGER
    AGG -->|"Locked Pre-Outcome Call"| LEDGER
    LEDGER -.->|"Shadow Weights & Regime SoPs"| LAB
```

### How Every Layer Improves Upon v2

#### Layer 1: Deterministic Quantitative Core + Hard MQL5 Risk Firewall
1. **Shift cadence from M15 → H1/H4 (and signal-gated calls):**
   - Run **H1 decisions** (with SL/TP scaled to `ATR(H1)` and an 8–24h grading horizon) and/or **H4 decisions** as the primary stream; keep M15 strictly as a shadow comparison or entry-timing sub-layer.
   - Moving M15 → H1 halves spread+commission cost in R-units and cuts LLM volume 4×; moving to H4 cuts costs ~4× and volume 16×.
2. **Parallelize watchlist processing & fix chart/data sync:**
   - Write requests for *all* watchlist symbols in one batch (or compute indicators directly in Python from exported OHLC CSVs without needing 4 sequential helper-chart screenshot stalls!) so all symbols are analyzed within **5–15 seconds of bar close**, eliminating the 16-minute cascade and intra-bar lookahead.
   - Verify `SERIES_SYNCHRONIZED` before exporting bars or taking screenshots. Check each symbol's own bar timestamp and trading session status (`SYMBOL_TRADE_MODE` + fresh tick age) so gold maintenance breaks and weekends never fire stale requests.
   - Use atomic writes in MQL5 (write to `.tmp` then `FileMove(..., FILE_REWRITE)`), and throttle `ShowStatus()` `scoreboard.txt` reads to every 15–30s (or only on mtime change).
3. **Dual-Mode Architecture (Test Direct Vote vs. Quant-Candidate + LLM Judge A/B):**
   - Implement clean, deterministic, evidence-backed quantitative base strategies in Python/MQL5 (starting with **D1/H4 time-series trend + H1 pullback** and **Osler round-number breakout/fade**, both backtestable on 10+ years of tick/bar data without LLM memorization bias).
   - Let the 3 LLMs act as **Independent Regime/Macro Judges** that output:
     - `regime`: `TRENDING | RANGING | VOLATILE_EVENT | UNCERTAIN`
     - `p_up`, `p_down`, `p_neither` (summing to 1.0, for hitting `+k·ATR` vs `-k·ATR` within horizon)
     - `verdict`: `APPROVE | HALF_SIZE | VETO` (or `BUY | SELL | HOLD` in shadow direct-vote mode)
     - `falsification`: explicit price/macro invalidation condition
     - `cites_web_news`: boolean + source domain
   - Grade **three parallel equity curves** identically on every episode: (a) **Quant-only baseline**, (b) **Quant + Multi-LLM Judge/Veto**, (c) **Direct Multi-LLM Vote**, plus (d) **Random entry** & **D1 trend** nulls. Now you have irrefutable proof of whether the LLMs actually add positive Veto Alpha after costs.
4. **Hard MQL5 Risk Firewall (Non-Negotiable Code Limits):**
   - **Sizing:** `0.25%–0.5%` of `MathMin(balance, equity)` per episode using `SYMBOL_TRADE_TICK_VALUE_LOSS`. **Never floor up to `minL`:** if calculated lots `< minL` and risking `minL` exceeds `1.5×` target risk, **skip the trade** and log why. Derive lot rounding precision dynamically from `SYMBOL_VOLUME_STEP`.
   - **Multiplier:** Cap risk multiplier at **`[0.5, 1.0]`** (downward-only). Never scale above `1.0×` until `n_eff ≥ 200` independent episodes prove `P(μ > 0) ≥ 0.95`.
   - **USD-Cluster & Portfolio Cap:** Compute signed USD risk exposure across all open positions (long EURUSD/GBPUSD/AUDUSD/NZDUSD/XAUUSD/XAGUSD = `-USD`; long USDJPY/USDCHF/USDCAD = `+USD`). Cap single-direction net USD risk at **1.5× single-trade risk**, total open risk at **≤ 2.0%**, and **XAGUSD** at **≤ 0.5× FX risk**.
   - **Circuit Breakers (Equity incl. floating P/L + swap + comm):**
     - Daily stop: `-2.0%` from 00:00 UTC equity (halts new entries until next day).
     - Weekly stop: `-5.0%` (halts until Monday + sends alert).
     - Peak-to-trough drawdown: `-5%` halves base risk; `-10%` switches EA to `DRY_RUN` halt pending manual review.
   - **Microstructure & Event Guards:**
     - **Spread filter:** `spread <= 0.12 * ATR(decision_TF)` AND `spread <= 2.0 * hourly_median_spread`.
     - **Fix & Rollover blackouts:** Block new entries `15:55–16:05` London time (wider `15:45–16:10` on month-end), `14:55–15:05` GMT, Tokyo open `00:00–00:15` GMT, and broker rollover `21:50–22:15` UTC.
     - **Tier-1 News (NFP, US CPI, FOMC + press conference, ECB/BoE/BoJ):** Block new entries `-30 / +60` min (others `±30` min) AND halve or flatten open positions 15 min before Tier-1 releases. Match XAU/XAG explicitly to `USD` events regardless of broker base/quote naming.
     - **Weekend flattening:** No new entries after Friday `18:00` UTC; close all open trades by Friday `20:00` UTC.
     - **Fix order-of-operations:** Check news/spread/price-drift *before* closing an opposite trade, and verify close succeeded before opening a reverse trade.
   - **Grade-to-Live Alignment:**
     - **Price-drift guard:** Reject entry if `|current_price - request_price| > 0.30 * ATR` (or stale `> 60s`).
     - **Time exit:** Automatically close positions after `horizon_bars` (matching the grader!).
     - **Fill write-back:** Write `fill.json` (actual fill price, unix timestamp, slippage, commission, ticket) back to the bridge so the ledger grades *real* execution.
     - **Bridge heartbeat:** Bridge updates `control/heartbeat.txt` every 15s; if stale `> 120s`, EA halts new entries (while still managing stops, time exits, and risk breakers independently).

#### Layer 2: Numbers-First Features + Safe Sanitized News Pipeline
- **Numbers first, screenshots optional (and A/B tested):** Send exact pre-computed numeric features in structured JSON/text: bid/ask/spread-in-ATR, M15/H1/H4/D1 ATR & volatility percentile (20d EWMA vs 1y), EMA 20/50/200 distances & slopes, RSI(14), ADX(14), recent swing highs/lows, distance to nearest round numbers (`00`/`50` levels per Osler), current session, and D1/H4 trend state. Run a controlled **A/B shadow test** comparing *numbers-only* vs *numbers + annotated H4/D1 screenshots (with printed price/level labels)* on identical timestamps before paying vision-token latency.
- **Eliminate the Lethal Trifecta (`S1`/`S2`):**
  - Strip account balance, equity, leverage, and closed-deal P&L from any web-facing or trading prompt.
  - Replace open LLM web browsing during trade calls with a **Python allowlisted news/macro fetcher** (central-bank RSS, official calendar, major wires, FRED/DXY/US2Y/US10Y/VIX snapshots).
  - Deterministically **strip hidden HTML** (`display:none`, zero-width chars, comments) and **Unicode-normalize (NFKC + confusable check)** every headline (per Rizvani et al. 2026), log URL + SHA-256 content hash, and pass through a **tool-less summarizer** into a strict JSON schema (`event, timestamp_utc, source, currency, impact, summary`) before voting models see it.
  - Flag/block HOLD→trade flips that cite web claims absent from the trusted calendar, and alert on synchronized 3-of-3 flips within one bar.

#### Layer 3: True Voter Independence & Calibrated Ensembling
- **Strip all anchoring from prompts:** Remove the scoreboard, rival totals, `PASSIVE` labels, `DROUGHT` exhortations, the scoring formula, and the named consensus bias table from trade prompts. Keep scoring 100% inside the bridge.
- **Separate market read from open-position management:** Ask models to judge the market *blind* to whether you hold a position (eliminating status-quo/anchoring bias); let deterministic EA/bridge logic decide hold/close/reverse from the blind consensus.
- **Kill drought mode:** Remove `drought_decisions` entirely (with 4 symbols at M15 it fired every 3 hours in dead Asian chop). If you want coverage diagnostics, plot each model's **risk–coverage curve** instead of forcing low-conviction trades on a timer.
- **Equal weights live, adaptive weights in shadow:** Keep equal weights across active non-errored voters live (respecting the forecast-combination puzzle) while running **sleeping-experts Hedge with fixed share** (`η ≈ 0.05–0.10`, `α ≈ 0.005–0.01`) and **Bayesian shrinkage** (`k ≈ 100–150` on `n_eff`) in shadow until out-of-sample data proves they beat equal weights.
- **Measure error correlation & directional bias:** Track pairwise error correlation `P(B wrong & same side | A wrong)` and per-model BUY:SELL skew vs realized up:down skew (preventing the TradeRank Season 1 bias trap).

#### Layer 4: Scientifically Rigorous Forward Ledger & Offline Quant Lab
1. **Proper Dual-Stream Scoring (Zero Gaming):**
   - **Decision Stream:** `HOLD = 0.0`. `BUY/SELL = net_R - τ` (`τ ≈ 0.03–0.05R`, deducting actual spread + round-trip commission + slippage). Drop the `0.5 + conf/200` multiplier and drop the `0.25× LEAN` phantom trade.
   - **Information Stream (graded on EVERY call including HOLD):** Elicit 3-way probabilities `(p_up, p_down, p_neither)` for hitting `+k·ATR` before `-k·ATR` within the horizon, scored via strictly proper **multi-class Brier Skill Score** against the rolling base rate (`BSS = 1 - BS / BS_climatology`). Grade daily macro bias via proper Brier skill `0.3 × (1 - 4(p_up - y)²)`.
   - **Reliability Stream (separate!):** CLI/API errors, timeouts, schema misses, and rate limits record as **abstentions** in an operational uptime metric — *never* as `-0.20` forecasting points.
   - **Model-Version Partitioning:** Log exact `model_id` returned by the API/CLI on every call and partition stats / reset shrinkage priors whenever a vendor changes model version.
2. **Honest Grading & Statistical Hygiene:**
   - **Grade from answer timestamp using M1 bars** (resolving intra-bar SL/TP ambiguity accurately and eliminating pre-call lookahead `G1`). Also grade live trades from EA fill write-back.
   - **Episode & cluster deduplication:** Merge overlapping same-symbol, same-direction calls inside an open horizon into **1 episode**; group simultaneous USD-correlated trades into **1 cluster** (`n_eff`). Credit strategies once per episode, never 3× per bar.
   - **Incremental ledger state:** Maintain an append-updated in-memory state (replayed once on startup for hash-chain verification), eliminating the O(N²) slowdown (`G4`), and add automatic request-folder archival/pruning (`O2`, e.g., delete PNGs older than 14 days while preserving compact JSON logs).
   - **Null baselines & permutation tests:** Automatically compute and print alongside every `--scores` report: (a) always-flat, (b) deterministic D1-trend baseline, (c) random entry with identical SL/TP geometry, and (d) within-bar cross-symbol vote-shuffle permutation p-value (`TradingAgents #1630`), plus block-bootstrapped 95% confidence intervals (blocks ≥ 1 day).
   - **Replace noisy strategy churn:** Deprecate/zero-weight unsupported strategies (`liquidity_sweep`, `session_breakout`, `news_momentum`, `range_reversion`, `momentum_divergence`). Replace 8-trade promotion with skeptical-prior Bayesian promotion (`μ ~ N(0, 0.1²)`, `P(μ > 0) ≥ 0.95`, `n_eff ≥ 30`, BHY FDR / Deflated Sharpe tracking *all* candidates ever tried). Replace 20-trade rolling retirement with **CUSUM** (`k = 0`, `h ≈ 25σ_R`) or **ADWIN** (`δ = 0.01`).
   - **Upgrade daily research into an AQuA-style offline quant sandbox (P3):** Instead of letting LLMs invent un-testable prose strategies daily, let daily research produce (1) a sanitized macro/event calendar brief (dated, no vote tally), and (2) offline hypotheses tested as **explicit deterministic Python rule diffs** inside a sealed purged walk-forward backtester with realistic FX/gold spread+commission+slippage and PBO/DSR gates before anything touches live capital.

---

## 6. Prioritized Implementation Roadmap

| Phase | Goal | Concrete Engineering Deliverables | Effort |
|---|---|---|---|
| **P0 — Stop the Bleeding & Patch Critical Bugs** | Fix broken/dangerous code before running even on demo | 1. Fix gold comma regex (`T1`) & prompt-echo `BUY` bug (`T2`).<br>2. Fix Gemini dead CLI (`O1`) — add Direct Official API transport (OpenAI/Anthropic/Gemini) + optional `agy` CLI.<br>3. Close `S1`/`S2`/`S3` security holes (no `Read`+`WebFetch` on host; strip account data from web prompts; remove `ufw allow 3389/tcp`; fix systemd `PATH`).<br>4. Fix EA `ExecuteDecision` close-before-filter order (`T3`), `CalcLots` silent min-lot blowup & equity/tick-value-loss (`T4`), `record_biases` broker-suffix bug (`G3`), `cleans` 3× overcount (`G2`), process-group timeout kill, stale `processing.flag` recovery, and automatic PNG pruning (`O2`).<br>5. Add EA hard risk firewall: daily `-2%` / weekly `-5%` / DD `-10%` equity stops, USD-cluster cap (`1.5×`), XAG half-risk, Friday flatten, London 4pm fix & Tier-1 news `-30/+60` + pre-event de-risk, bridge heartbeat, and lot multiplier cap `≤ 1.0`. | 2–3 days |
| **P1 — Make Measurement & Execution Honest** | Ensure every logged number reflects reality | 1. Switch primary cadence to **H1** (with H4 shadow stream); parallelize symbol requests so a full cycle completes in <15s.<br>2. Export M1 bars + EA fill write-back; grade from answer/fill timestamp on M1 (`G1`), deducting commission + slippage; add EA time exit & price-drift guard.<br>3. Rebuild `learning.py`: `HOLD = 0`, `net_R - τ` decision score, 3-way Brier skill score, separate error/reliability metric, `model_id` partitioning, episode/cluster `n_eff` deduplication, incremental state cache (`G4`), UTC timestamps (`G5`).<br>4. De-anchor prompts (remove scoreboard, drought mode, scoring formula, consensus vote tally); add strict JSON schemas & pre-computed numeric indicators.<br>5. Add null baselines (random, D1-trend, always-flat), within-bar permutation test, and full unit/integration tests for `ai_bridge.py` + `learning.py`. | 3–5 days |
| **P2 — Neuro-Symbolic Hybrid & Controlled A/B Validation** | Discover where LLMs actually add net-of-cost edge | 1. Implement 2 deterministic quant candidate generators (D1/H4 trend pullback + Osler round-number breakout/fade) and run **Multi-LLM as Regime/Macro Judge & Veto** alongside Direct Vote in shadow.<br>2. Replace open LLM web search with allowlisted Python macro/news pipeline (hidden-HTML strip + NFKC normalization + tool-less schema summarizer + URL hash log).<br>3. Run controlled A/B shadow tests on identical bars: (a) Numbers-only vs Numbers + annotated H4/D1 screenshots, (b) H1 vs H4, (c) Quant-only vs Quant+LLM-Veto vs Direct-LLM-Vote, (d) Equal weights vs Fixed-Share Hedge.<br>4. Add CUSUM/ADWIN drift alarms, per-model reliability diagrams (ECE/Brier), bias-skew monitoring, and Telegram/Discord alerting. | 1–2 weeks |
| **P3 — Offline Sandboxed Quant Lab (AQuA-style)** | Turn "self-learning" from noise-chasing into real quant R&D | 1. Replace daily prose strategy invention with a sealed walk-forward backtest sandbox (real tick/M1 history, variable spread + commission + slippage, purged K-fold / CSCV PBO + Deflated Sharpe).<br>2. Let LLMs propose parameterized rule/feature diffs offline; promote to paper trading only after passing statistical hurdles (`t ≥ 3` / DSR / PBO `< 0.25`), then forward-validate for 100+ independent episodes before risking live capital. | 2–3 weeks |

---

## 7. Key References Verified in This Audit

- **New Empirical & Academic Sources (Not in Claude's Report):**
  - `u/Obside_AI` (`r/algotrading`, Nov 23, 2026): *Results of nearly 20,000 live paper trades from 16 AI models over 1 year (no resets)* — [Reddit](https://www.reddit.com/r/algotrading/comments/1y3miyv/results_of_nearly_20000_live_paper_trades_from_16/)
  - `u/pawozakwa` (`r/algotrading`, Feb 18, 2026): *Results from pivoting an LLM from "Price Action Reader" to "Macro-Regime Detector"* — [Reddit](https://www.reddit.com/r/algotrading/comments/1r8izk8/results_from_pivoting_an_llm_from_price_action/)
  - ClawStreet (`r/algotrading`, Apr 8, 2026): *72 agents and 3,870 trades* — [Reddit](https://www.reddit.com/r/algotrading/comments/1sf8o4s/i_built_a_platform_where_ai_agents_trade_stocks/)
  - `r/algotrading` & `r/quant` practitioner threads (2026): [`1tdeu7b`](https://www.reddit.com/r/algotrading/comments/1tdeu7b/built_a_multiasset_algo_trading_bot_from_scratch/), [`1v42762`](https://www.reddit.com/r/algotrading/comments/1v42762/regime_filters_matter_more_than_your_entry_rule/), [`1ssjzvo`](https://www.reddit.com/r/quant/comments/1ssjzvo/why_im_skeptical_about_using_llms_directly_for/), [`1qbvzxn`](https://www.reddit.com/r/algotrading/comments/1qbvzxn/llms_are_not_the_right_tool_for_algo_trading/)
  - TradeRank.ai Seasons 0–11 & postmortems (Dec 2025 – Nov 2026): [Competitions](https://www.traderank.ai/competitions), [5 Lessons From 1,782 Live AI Trades](https://www.traderank.ai/blog/five-lessons-ai-trading-decisions), [Season 11 Daily Log](https://www.traderank.ai/llm-trading-leaderboard)
  - Xia et al. (May 2026, *Expert Systems with Applications*): *Agentic Trading: When LLM Agents Meet Financial Markets* — [arXiv:2605.19337](https://arxiv.org/html/2605.19337v1)
  - Zhu et al. (May 2026): *From Knowing to Doing (KTD-Fin)* — [arXiv:2605.28359](https://arxiv.org/abs/2605.28359)
  - Yao et al. (Jun/Oct 2026): *Execution Realism and Reproducibility in LLM-Based Trading Systems* — [arXiv:2606.08285](https://arxiv.org/abs/2606.08285)
  - Guo et al. (Aug/Sep 2026): *AQuA: Recursively Self-Improving Quantitative Trading Research Agents* — [arXiv:2608.12841](https://arxiv.org/abs/2608.12841)
  - Asadi & Safabakhsh (Aug 2026): *Regime-Aware Portfolio Management via Retrieval-Augmented LLM-Guided Expert Switching* — [arXiv:2608.28252](https://arxiv.org/html/2608.28252v1)
  - Google Gemini CLI Deprecation for Individual Accounts (Jun 18, 2026): [`google-gemini/gemini-cli#28017`](https://github.com/google-gemini/gemini-cli/discussions/28017) & [Antigravity CLI guide](https://www.aibuilderclub.com/blog/antigravity-cli-guide)
  - Claude Code Headless & Bare Mode Docs (Nov 2026): [Claude Code Docs](https://code.claude.com/docs/en/headless) & [Docker isolation patterns](https://camelai.com/blog/claude-code-headless-docker)
  - Verified Nov 2026 API Pricing: [NavyaAI Comparison (Nov 20, 2026)](https://www.navyaai.com/guides/llm-api-pricing-comparison)
- **Validated Core Sources From Claude's Research Notes:** Gneiting & Raftery (2007), Oesterheld & Conitzer (Decision Scoring Rules), Bailey & López de Prado (MinTRL, DSR, PBO), Harvey/Liu/Zhu (t > 3), Lo (2002), Britten-Jones et al. (2011), Cesa-Bianchi & Lugosi (Hedge/Fixed Share), Freund et al. (Sleeping Experts), Bifet & Gavaldà (ADWIN), FINSABER (KDD 2026), StockBench, LiveTradeBench, HKU Agentic Trader, Lopez-Lira et al. (Memorization), Hu et al. (2026 Candlesticks), FinChart-Bench, Chen/Didisheim/Somoza (NBER w34965), Choi et al. (NeurIPS 2025 Debate vs Vote), Kim et al. (ICML 2025 Correlated Errors), Wang & Saxena (Oct 2026 Information Injection), Rizvani et al. (Jan 2026 Adversarial News), Osler (NY Fed SR125), Chaboud et al. (Fed IFDP 823), Michelberger & Witte (WM/R 4pm Fix), Harvey et al. (2018 Volatility Targeting), RBC (Gold regime change), and BIS (2025 FX survey).
