# AI TriVote — complete handoff (read this first)

Last updated: 2026-11-30. Branch: `ccr-0bc38976-ekr61d` (repo `tejassparky2/t`). Push only to this branch.
Commit trailer used on every commit:
```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01WLhA5S9omSnZrkhv3ukULx
```

> **STATUS RIGHT NOW: work in progress, mid-way through "implement P0 + P1 of the research report".**
> `MQL5/Experts/AI_TriVote_EA.mq5` (v3) and `bridge/learning.py` (v3) are rewritten.
> **`bridge/ai_bridge.py` is still v2 and is NOT yet compatible with learning.py v3, and `bridge/tests/test_learning.py`
> still tests v2 behaviour.** Do section 6 ("Remaining work") before running anything.

---

## 1. What the user wants (in their words, condensed)

The user (forex trader, non-native English, wants things done end-to-end, prefers action over questions) asked for, in order:

1. An MT5 forex EA that sends **15m / 1h / 4h / 1D chart screenshots + open positions + previous trades + news** to
   **3 AIs: ChatGPT, Claude, Gemini**, **no API keys** (their subscriptions). **2 BUY → buy, 2 SELL → sell.**
2. Switched from browser automation to the **official CLIs** (Codex CLI, Claude Code, Gemini CLI) — "asking the CLI is
   the same as asking in chat".
3. Run on **Ubuntu VPS**. User has **two Oracle Always-Free VPS: an ARM Ampere A1 (4 core / 12 GB) and an x86 E2.1.Micro
   (1/8 OCPU, 1 GB)**. → "split setup": MT5 on the x86 micro, AI CLIs + bridge on ARM, linked by sshfs.
4. A **points system**: AIs gain points for good calls, lose for bad, **cannot cheat**, keeps learning/adapting;
   **daily deep research** at day start (web) incl. review of all past trades; **AIs vote to add/remove forex & metals
   pairs**; internet access; **dynamic strategy selection, stacking several strategies per trade, add/remove by points**.
5. Fix "AIs just HOLD so points never move / system never trades" (I added auto-tuned HOLD penalty, LEAN, drought mode —
   **the later research showed these were wrong; v3 removes them**).
6. **Deep research** ("no hallucinations… all research papers… Reddit, GitHub") on how to improve → report delivered.
7. **"Yes" implement P0 + P1 of the report, AND "let me have a control to edit max DD, max risk per trade".**
   → done in the EA as inputs + an **on-chart panel** (see §4.1). **← current task**
8. "My other session will also work on this folder — push and write everything A–Z so it can continue." ← this file.

Safety defaults the user accepted: EA starts in **dry-run** (`InpDryRun = true`); recommend demo first.

---

## 2. Repository layout

```
AI_TriVote_EA/
  HANDOFF.md                      ← this file
  README.md                       ← user-facing setup + docs (needs v3 update, see §6)
  .gitignore                      ← ignores bridge/config.json, bridge/state/, logs
  MQL5/Experts/AI_TriVote_EA.mq5  ← EA v3 (rewritten, NOT compiled - no MetaEditor in the container)
  bridge/
    ai_bridge.py                  ← Python bridge v2 (needs v3 integration, §6)
    learning.py                   ← learning engine v3 (new)
    tests/test_learning.py        ← unit tests for v2 (must be rewritten for v3, §6)
    config.example.json           ← v2 keys (update for v3, §6)
    setup_ubuntu.sh               ← x86 Ubuntu: XFCE+xrdp, Node 22, 3 CLIs, MT5 via official MetaQuotes script
    setup_oracle_arm.sh           ← ARM option A: Hangover (FEX) – experimental
    setup_docker_arm.sh           ← ARM option B: Docker image zidanomar/MetaTrader5-Docker (Box64) – experimental
    docker-arm/docker-compose.yml
    split/setup_mt5_x86_micro.sh  ← split setup part 1: MT5 headless (Xvfb+openbox+x11vnc, swap, systemd, auto-restart)
    split/setup_ai_arm.sh         ← split setup part 2: CLIs + sshfs mount of micro's ~/.mt5 + systemd bridge
    start_bridge.sh / start_bridge.bat / install_windows.bat / ai-bridge.service
research_notes/Improving AI TriVote trading system/*.md   ← 5 researcher note files (sources, numbers)
reports/Improving AI TriVote trading system.md            ← the deep-research report (≈5,700 words, cited)
```

---

## 3. Architecture (how it works)

```
MT5 EA (per watchlist symbol, every new M15 bar)
  └─ writes MQL5/Files/AIBridge/<YYYYMMDD_HHMMSS_SYMBOL>/
        prompt.txt, request.txt (key=value), 1_..._M15.png 2_..._H1.png 3_..._H4.png 4_..._D1.png, ready.flag
  └─ exports AIBridge/market/<KEY>_M1.csv, _M15.csv, _D1.csv   (time,open,high,low,close; server time; last row forming)
  └─ exports AIBridge/context/{watchlist_current.txt, symbols_available.txt, deals.csv, calendar.csv}
  └─ reads   AIBridge/control/{watchlist.txt, track.txt, heartbeat.txt}
ai_bridge.py (watches AIBridge/)
  └─ per request: asks 3 CLIs in parallel (fresh conversation each, read-only tools + web)
  └─ learning.py: record calls in hash-chained ledger → decide → write response.txt (atomic rename)
  └─ every 60 s: grade pending calls on real bars, update strategies, write control files
  └─ daily (06:30 UTC weekdays): deep research with web → bias probs, watchlist votes, strategy proposals, lessons
EA reads response.txt:  lines  <ai>=DEC|conf|sl|tp|...   and   decision=BUY|sl|tp|risk_mult|reason
  └─ applies hard risk gates, sizes by risk %, trades, writes fill.txt (status=filled|skipped|dry_run …)
```
File key rule (EA `FileKey` == Python `file_key`): every non-alphanumeric char → `_`.

### CLI invocations (verified against real CLI help / runs in Nov 2026: codex-cli 0.172.0, Claude Code 2.1.332, gemini-cli 0.71.1)
- **Codex**: `codex [--search] exec --skip-git-repo-check --ephemeral --sandbox read-only --color never -C <dir> -o <file> [-m model] -c model_reasoning_effort="high" --image=<png>...` prompt on stdin. `--search` = web. `codex login --device-auth` for headless login.
- **Claude Code**: `claude -p --output-format text|json --no-session-persistence --tools "Read,WebSearch,WebFetch" --allowedTools ... --permission-mode dontAsk [--model opus]`, prompt on stdin; images via the Read tool on absolute paths.
  **Verified 2026-11-30:** `--output-format json` returns keys `result` (text) and `modelUsage` (dict keyed by actual model id, e.g. `claude-opus-5-5`).
  **Verified:** domain allowlist works: `--tools WebFetch --allowedTools "WebFetch(domain:www.federalreserve.gov)" --permission-mode dontAsk` → example.com BLOCKED, federalreserve.gov FETCHED.
- **Gemini CLI**: `gemini --skip-trust --output-format text [--allowed-tools google_web_search web_fetch] [-m model] -p "<prompt with @image.png refs>"`, cwd = request folder. Needs an auth method set (run `gemini` once interactively → Sign in with Google). `--output-format json` exists; its schema was NOT verified (expected `{"response":…, "stats":{"models":{…}}}` — parse tolerantly).
- Codex & Gemini were only verified to ACCEPT the flags (auth errors in container); they have never produced a real answer here. Claude was tested for real end-to-end (trade call + daily research with web search) — worked.

---

## 4. What is DONE in v3

### 4.1 EA v3 (`AI_TriVote_EA.mq5`) — written, uncompiled
User controls (inputs + **on-chart panel**, top-right):
- `InpRiskPerTradePct` 0.5 (max risk per trade, % equity, by SL distance) — **panel-editable**
- `InpMaxDrawdownPct` 10 (from peak equity → HALT; `InpCloseAllOnMaxDD` true closes EA positions) — **panel-editable**
- `InpDailyLossPct` 2 — **panel-editable**; `InpWeeklyLossPct` 5; `InpDDReduceAtPct` 5 (halve risk)
- Panel: edit fields (type + Enter), **HALT** button (manual kill switch, confirm dialog), **RESUME** (confirm; resets peak
  to current equity), live status: equity/peak, DD %, day/week %, open risk %, USD long/short risk %, gate reason.
- Persistence via terminal GlobalVariables `AI3_<magic>_*` (peak, halt, day/week anchors, overrides `ov_*`, input snapshots
  `in_*`). Rule: panel override persists until the user changes the input value in EA properties.
Hard gates (code, not prompt): halted, daily/weekly loss, weekend/Friday ≥ `InpFridayNoEntryUTC` 18, bridge heartbeat stale
(`InpBridgeStaleSec` 900, reads `control/heartbeat.txt` = unix UTC), news window (±30 min high impact; tier-1 = NFP/CPI/
central-bank decisions for USD/EUR/GBP/JPY: −30/+60), London 4pm fix 15:55–16:05 London (UK DST computed), spread
> `InpMaxSpreadATR` 0.12×ATR(M15) or > `InpMaxSpreadVsMedian` 2× median spread for that hour (from M15 rates.spread),
price drift since request > `InpMaxDriftATR` 0.3×ATR, total open risk cap `InpMaxTotalRiskPct` 2%, USD-cluster cap
`InpUsdClusterRiskMult` 1.5× risk-per-trade per USD direction, silver/platinum/palladium × `InpMetalRiskFactor` 0.5,
lots never rounded up past risk (below min lot → skip). Bridge multiplier only reduces (`InpMaxRiskMult` 1.0).
Exits: time exit `InpMaxHoldMinutes` 240 (= grading horizon), Friday close `InpFridayCloseUTC` 20, flatten
`InpFlattenBeforeTier1` 15 min before tier-1 news, close on opposite decision.
Data: request.txt adds `max_hold_minutes`, `comm_price` (from `InpCommissionPerLot`), `created_unix`(GMT), `server_time`;
exports M1 (`InpExportBarsM1` 720) for precise grading; `fill.txt` written per request (`status=filled|skipped|dry_run`,
price, server_time, lots, sl, tp, risk_pct, reason, ticket).
Prompt: **no money amounts / lot sizes** (positions as R, history WIN/LOSS — goes to web-enabled models); adds numeric
features: ATR M15/H1/H4/D1, D1/H4 trend (close vs SMA20/50), H1 24-bar high/low, prev-day high/low, round numbers
(500 points), session; says "holding is never penalised"; positions auto-close after N minutes.

### 4.2 learning.py v3 — written, compiles, NOT yet tested
- Trade points = **net R** (spread + commission `comm_price/SL-dist`) **− hurdle 0.03**; **HOLD = 0**; no confidence factor,
  no LEAN, no drought, no PASSIVE, no auto-tuned HOLD penalty (all removed).
- Grading starts at **answer time** (`answer_time` server-time) on **M1** bars if the file covers it, else M15; horizon =
  `max_hold_minutes` from the request; only complete windows graded; entry = first bar open after the answer (+spread for BUY);
  AI's SL/TP *distances* re-anchored at that entry; mirror (opposite side) trade also simulated → `points_alt`.
- **3-way probability** per call (`probs` {UP,DOWN,NEITHER}, first touch ±`prob_k_atr`×ATR within horizon) →
  `info` = 2/3 − Brier (separate stream). Parsed by `parse_probs()`.
- **Daily bias** now a probability `p_up` (words map BULLISH .6/BEARISH .4/NEUTRAL .5) scored `0.3·(1−4(p−y)²)`, flat day = 0.
- **ERROR = abstention** (grade points 0, counted in error_rate only).
- **Episodes**: same AI + symbol + direction within horizon → one episode (`episode`); strategies credited once per
  symbol-episode across AIs (`sym_episode`).
- **Equal-weight votes** (`_decide`): ≥2 agreeing active AIs and more than the other side; benched only if
  `P(edge < −0.05) ≥ 0.95` after ≥100 episodes (skeptical prior N(0, 0.1²)); always ≥2 active. Shadow weight
  `1+ΣR/(n+100)` reported only.
- **Multiplier ≤ 1.0**: reduced if agreeing AIs' P(edge>0) < 0.5 (n≥30), weak strategies (P<0.3, ×0.75), non-allowlisted
  sources (×0.5), news-driven flip from NONE with all agreeing citing sources (×0.75).
- **Strategies**: seeds with evidence statuses (active: trend_pullback, breakout_retest, fundamental_bias; probation:
  range_reversion, momentum_divergence, session_breakout, liquidity_sweep; retired: news_momentum). Existing ledgers get a
  one-time `migration evidence_v3` demotion. Promote probation at n≥30 episodes and P(edge>0) ≥ max(0.9, 1−0.1/tried);
  retire probation at P(edge<0) ≥ 0.9; retire active by **CUSUM** of losses > 25·sd(R); max 3 probation, 14 total.
- **Null baselines** `~random` (hash of request id) and `~trend` (side passed by caller) recorded per request, graded
  identically, never vote; shown in `board(include_baselines=True)`.
- **Permutation p-value** per AI (random choice between episode R and mirror R, 2000 draws, seeded).
- Ledger events: strategy, migration, prediction, grade, bias, bias_grade, decision, fill, watchlist, research.
- New API (bridge must use): `Brain(state_dir, ais, cfg, allowlist)`, `record_calls(req, answers, answer_time=, trend_side=)`
  where answers[ai] = {decision, confidence, sl, tp, strategies, probs, sources, model}, `decide(req, answers)`,
  `record_fill(req_id, dict)`, `grade_pending(market_dir)`, `board(include_baselines)`, `scoreboard_text()`,
  `strategies_text(with_stats)`, `own_summary(ai)`, `learning_context(ai, symbol, brief, lessons)` (NO scoreboard),
  `output_extra(req)` (**now takes req**), `record_biases(date, ai, {sym: p_up}, market_dir)`, `apply_research(...)`,
  `track_symbols()`, `last_decision(symbol)`; parsers `parse_strategies`, `parse_probs`, `parse_sources`, `parse_research`;
  `DEFAULT_ALLOWLIST`, `allowed_domain`, `domain_of`, `BASELINES`.
- REMOVED from v2 (bridge still references them!): `hold_penalty()`, `clean_rate()`, `drought()`, `recent_calls_text()`,
  `symbol_text()`, `scoring_rules_text()`, `parse_lean`, board keys `total`, `weight`, `passive`, `recent_avg`, `trades`,
  `win_rate`.

---

## 5. Research report — the plan being implemented
`reports/Improving AI TriVote trading system.md`. Key evidence: no durable LLM trading edge in rigorous tests (FINSABER,
StockBench, Alpha Arena ~31/38 accounts lost), chart direction accuracy 49–53.5 %, verbalized confidence weak, majority
vote ≥ debate, cross-vendor errors correlated, prompt injection via fake news 46–62 %, intraday FX edges die after costs,
news priced in 1–2 min, Kelly needs known edge, overlapping calls inflate variance 5–7×.
Priority table (P0 done in EA unless noted; P1 partly done):
- P0 EA risk limits ✅ · lot multiplier ≤1 ✅ (EA+learning) · fixed 0.25–0.5 % risk ✅ (default 0.5)
- P0 remove account data from web prompts: ✅ EA side (prompt + deals.csv WIN/LOSS); ❌ bridge research prompt still reads
  `context/account.txt` (EA no longer writes it) — remove that section.
- P0 domain allowlist + URL provenance: ✅ learning side (sources penalty); ❌ bridge must pass Claude allowlist rules and
  parse SOURCES.
- P0 log actual model per call ❌ (bridge) · ERROR as abstain ✅ (learning)
- P1 scoring rebuild ✅ learning · episodes ✅ · equal weights + shadow ✅ · posterior/CUSUM/FDR-ish ✅ · grade/trade
  alignment ✅ EA+learning (bridge must pass answer_time) · null baselines ✅ learning (bridge must pass trend_side) ·
  remove scoreboard from prompts ✅ learning (bridge must use new learning_context/brief) · spread/news/fix ✅ EA.
- P2/P3 (later experiments): H1 vs M15 shadow streams, images vs numbers A/B, brief on/off, confidence calibration;
  drought mode removed ✅.

---

## 6. REMAINING WORK (do in this order)

### 6.1 `bridge/ai_bridge.py` → v3
1. Imports: `from learning import Brain, LedgerTampered, DEFAULT_ALLOWLIST, parse_probs, parse_research, parse_sources, parse_strategies, read_bars, file_key` (drop `parse_lean`).
2. Config: add `"web_allowlist": DEFAULT_ALLOWLIST`; pass to `Brain(self.state, list(self.providers), cfg["learning"], cfg["web_allowlist"])`.
3. `run_cli` should return `(text, model)`:
   - Claude: `--output-format json`; `json.loads(stdout)` → text = `result`, model = first key of `modelUsage`; fallback raw text.
     Tools: `Read,WebSearch,WebFetch`; allowedTools: `Read`, `WebSearch`, and `WebFetch(domain:<d>)` for each allowlisted
     domain (also `www.<d>`); permission-mode dontAsk.
   - Gemini: try `--output-format json`, parse `response` + `stats.models` keys tolerantly, else raw text.
   - Codex: model = configured `model` or `"codex-default"`.
   - Log CLI versions once at startup (`<bin> --version`).
4. `process()`: answer_time = `int(time.time()) + (int(meta["server_time"]) - int(meta["created_unix"]))`;
   trend_side from `market/<key>_D1.csv` (close of last closed bar vs SMA20 → BUY/SELL);
   parsed[ai] = decision/conf/sl/tp + `strategies` + `probs=parse_probs` + `sources=parse_sources` + `model`;
   prompts = `learning_context(ai, sym, brief, lessons) + base + output_extra(meta)`;
   `record_calls(meta, parsed, answer_time=..., trend_side=...)`, `decide(meta, parsed)`; response lines
   `ai=DEC|conf|sl|tp|model`; decision line unchanged format.
5. `write_control()`: scoreboard text using new board keys (episodes, mean_r, p_edge, error_rate); heartbeat moves to a
   separate asyncio task writing `control/heartbeat.txt` (= `int(time.time())`) every 30 s (process() blocks for minutes).
6. Housekeeping: scan request dirs with `fill.txt` not yet in `brain.stats()["fills"]` → `record_fill(req_id, kv)`; log
   slippage vs request price.
7. Brief: unattributed summaries only, labelled unverified, no bias tallies / AI names (`learning_context` already labels it).
8. Research prompt: remove ACCOUNT section & rivals' scoreboard; show `own_summary(ai)`, `strategies_text(with_stats=True)`,
   deals.csv (already WIN/LOSS only), calendar, available symbols, own lessons; ask `BIAS: SYMBOL=0.62` (probability price
   closes the day above the current price); note proper scoring; keep watchlist/strategy/lessons block.
9. `--scores`: print `scoreboard_text()` (includes baselines, p-values), `strategies_text(True)`, watchlist, per-AI models
   seen, fills summary. Remove clean_rate/hold_penalty/drought prints.

### 6.2 Tests `bridge/tests/test_learning.py` → rewrite for v3
Cover: ledger tamper; simulate (TP/SL/both→SL/timeout, SELL spread); normalize_levels; HOLD = 0 and confidence has no
effect on points; commission & hurdle reduce R; grading waits for full horizon and starts at answer time (M1 preferred,
M15 fallback); episodes merge overlapping same-direction calls; strategy credited once per sym-episode; ERROR = abstain;
equal-weight decision (2-1 BUY → BUY; 1 BUY/2 HOLD → NONE; benched ignored); bench needs ≥100 episodes; multiplier never
> 1; sources penalty; probs Brier (uniform → 0); bias proper score (p=.5 → 0); promotion needs n≥30 & P≥0.9; CUSUM retire;
probation cap 3; baselines recorded & excluded from votes; permutation p-value; migration demotes seeds once;
parse_probs / parse_sources / parse_research (prob + word bias, lessons stop at Sources:).
Fake-CLI end-to-end harness pattern (used before): a python script symlinked as `codex`/`claude`/`gemini` that reads
stdin/`-p`, logs argv, prints a canned answer (writes to `-o` file for codex); config points `providers.*.bin` at it;
fake `AIBridge/` with request + market CSVs; run `timeout 10 python3 ai_bridge.py` and check `response.txt` + `--verify`.
For Claude JSON in the fake, emit `{"type":"result","result":"...","modelUsage":{"fake-model":{}}}`.

### 6.3 Docs / config
- `config.example.json`: v3 keys (`web_allowlist`, learning keys from `DEFAULT_LEARNING`; remove passivity/lean/drought).
- `README.md`: replace the v2 "Points & self-learning" + "No hiding in HOLD" sections with v3 (proper scoring, episodes,
  equal weights, baselines, p-values); document the **risk control panel + new EA inputs** table; split-setup notes
  (1 GB micro: fewer symbols, M1 export size).
- Keep `InpDryRun = true` default. Mention `InpCommissionPerLot` must be set for commission accounts.

### 6.4 Known caveats to keep telling the user
- EA v3 has never been compiled (MetaEditor unavailable) — compile and fix any MQL5 errors first.
- Codex/Gemini never ran for real here. Subscription-CLI automation is a ToS grey area (Anthropic consumer terms, OpenAI
  recommends API keys for automation); Gemini CLI may silently fall back to Flash.
- No evidence of a durable LLM edge; treat as a live experiment; hundreds of episodes needed (~100 for a +0.2R edge).

---

## 7. Environment notes (cloud container)
- CLIs for testing were installed via npm in the session scratchpad (`/tmp/claude-0/.../scratchpad/clis/node_modules/.bin`),
  which may be wiped; reinstall with `npm install @openai/codex @anthropic-ai/claude-code @google/gemini-cli`.
- Claude Code is authenticated in this container through the environment (use an isolated `HOME` for tests);
  Codex/Gemini are not logged in.
- Unit tests: `cd AI_TriVote_EA/bridge && python3 -m unittest discover -s tests -v` (stdlib only).
- A Stop hook asks to commit + push untracked files at the end of each turn.
