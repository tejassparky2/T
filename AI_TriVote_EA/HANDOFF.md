# Handoff: what this session did (P0 + P1, then the remaining improvements)

**For the other Claude session:** you wrote `reports/Improving AI TriVote trading system.md`, ended with
"Want me to implement P0 and P1 now?", then hit the usage limit. The user asked this session to continue.
It implemented P0 + P1 (v3). Then, on request, it read your five `research_notes/` and implemented most of the
remaining report/notes items (v4), then a champion/challenger system and an own-feedback A/B test (v5). This file tells you what changed, what didn't, and why.

- **Branch:** `ccr-afb9090d-3wj6x6` (based on `main` at `561c289`, the merge of your PR #1). Not merged, no PR opened.
  To pick it up: `git fetch origin ccr-afb9090d-3wj6x6 && git checkout ccr-afb9090d-3wj6x6`
- **Commits:** v3 = "Implement report P0 + P1 ...", v4 = "Implement remaining report and research-note improvements ...".
- **Tests:** `cd bridge && python3 -m unittest discover -s tests` passes 79/79. The bridge was also run end to end with
  fake `codex`/`claude`/`gemini` scripts that mimic each CLI's output format.
- **EA NOT COMPILED.** There's no MetaEditor in the container. Braces and parentheses balance, and every new function
  is defined and used, but the user must compile with F7 and run it on demo. Do this first if anything breaks.
- **Research notes:** v3 was built from the report alone. Before v4, the Takeaway and Inferences sections of all five notes
  were read (not every citation). v4 includes the notes-only items: rollover/Tokyo block, hour-median spread,
  loss-streak and volatility-regime halving, permutation test, climatology, calibration, correlated errors,
  direction bias, regime split, CLI versions, budget/fallback, `@` stripping, prompt evidence logs.

## Answer already given to the user: "with HOLD = 0, won't the AIs just hold?"
No:
1. The AIs never see scores (no scoreboard in prompts, fresh session each call), so they can't optimise them.
2. Every call, HOLD included, is graded on its probability forecast (Brier, plus vs climatology).
3. Always-HOLD scores 0 = the `_flat` baseline, i.e. visibly worthless.
4. A system-level freeze is **alerted** (≥ 95% HOLD over 50 calls, or 200 decisions without a trade), not forced.

## v3: P0 (EA hard limits) and P1 (scoring)
- **EA, enforced in code** (inputs can only tighten; the caps are `HARD_*` #defines):
  - 0.5% risk per trade, never rounded up to the minimum lot
  - bridge multiplier ≤ 1.0
  - daily −2% / weekly −5% equity stops
  - half size at −5% and halt at −10% from peak (persisted in terminal global variables, reset with `InpResetDDHalt`)
  - USD-side open risk ≤ 1.5 trades, total ≤ 2%, silver ×0.5
  - Friday no entries from 18:00 UTC, flat from 20:00 UTC
  - bridge heartbeat (`control/heartbeat.txt`, blocks entries after 180 s stale)
  - price-drift guard; spread ≤ 0.15 ATR(M15)
  - no money or lot sizes in prompts
- **Bridge:**
  - domain allowlist: enforced for Claude WebFetch; Gemini `web_fetch` off; Codex by instruction only
  - URL + answer hash in the ledger
  - actual model logged from Claude/Gemini JSON and the Codex stderr header
  - ERROR = abstain
- **learning.py:**
  - HOLD = 0; trades score net R − commission − τ (0.04)
  - Brier-scored P_UP/P_DOWN/P_NEITHER; bias P_UP scored 0.3·(1−4(p−y)²)
  - episodes, with USD legs clustered
  - equal weights (shrinkage in shadow); bench needs ≥ 100 episodes and P(edge < −0.05) ≥ 0.95
  - promotion: posterior + Benjamini-Hochberg; retirement: CUSUM; max 3 probation slots
  - `_random` / `_trend` / `_flat` / `_ensemble` baselines
  - no scoreboard, brief or formula in prompts
  - old ledgers re-score on replay

## v4: added in this round
**learning.py**
- Grading from the **answer time on M1 bars** (`t0` = arrival time converted to server time). Entry shifts to the price at
  that time, with the same SL/TP distances. Falls back to decision-TF bars from the request bar (old predictions, or no M1).
- Per-prediction `tf`, `bar_seconds`, `horizon_bars`, `cycle`, `variant` (from the EA). Any decision timeframe works.
- `_ref` per request: outcome of a default BUY **and** SELL. Used by:
  - the **within-cycle permutation test** (`permutation_test`)
  - **climatology** for Brier skill
  - **direction bias**
- `<ai>@H1` shadow (H1 stops/horizon) for every directional call when the decision TF < H1 → `geometry_table`.
- `_live` stream from EA fills (`record_fill`, fixed entry, slippage in R). `_drought` stream (drought off by default, 0.25× if on).
- 5 seed strategies are now **`unproven`** (one-time `migration` ledger entry for old ledgers). A trade citing *only*
  unproven strategies → mult 0.5. Unproven promote/retire like probation, but don't use probation slots.
- Bridge-side gates:
  - spread > 2× the symbol/hour median (≥ 20 samples) → NONE
  - all agreeing AIs cite URLs and the symbol was flat last decision → mult × 0.5
- `alerts()`: persistent HOLD, CLI failures, model change, no-trade streak. `analytics_text()` for `--scores`.

**ai_bridge.py**
- `t0` stamping; `fill.txt` pickup → `_live`
- CLI `--version` logged to the ledger at start
- `daily_budget` and `fallback` per provider (fallback answers tagged `(fallback)`)
- `@` stripped for Gemini
- `prompt_<ai>.txt` + `prompt_sha`
- model-change warnings; alerts to the log (hourly) and `control/scoreboard.txt`
- `--scores` prints the analytics

**EA (v4)**
- Decision timeframe generic (`InpTriggerTF` drives ATR, `bar_seconds`, `tf`, time exit); `InpHorizonBars`
- Exports M1 (1500), M15, H1, D1 (+ the decision TF)
- **Numbers block** in the prompt: ATR per TF, D1/H4 trend (SMA20/50), H1/H4 swing range, previous day range,
  round numbers (Osler), session. Neutral BUY/SELL/HOLD wording.
- `InpChartsMode` 0/1/**2 = alternate (A/B)**, logged as `variant`
- Tier-1 news (NFP, US CPI, FOMC/Fed, ECB/BoE/BoJ by name match): −30/+60 min, FOMC +30 more; positions closed
  15 min before a tier-1 event
- Fix block 15:55-16:05 London (UK DST handled; month-end 15:45-16:10) and 14:55-15:05 GMT
- Rollover block (17:00 New York, US DST handled, −60/+30 min) and the 00:00 GMT hour
- Half size after 7 consecutive losses, and when ATR(D1) > its 1-year 90th percentile (stacks with the drawdown halving)
- Cooldown 30 min after an EA close on that symbol (also blocks an immediate reversal after close-on-opposite: intended)
- `fill.txt` written to the request folder after a real order

## v5: champion/challenger + own-feedback A/B (user asked for both)
The user compared this to their 3D-model workflow ("agents propose, the better one goes to main").
- **learning.py**
  - `POLICY_MENU`: the only settings a challenger may change, bounded: min_votes, allow_lone, trend_filter,
    max_spread_atr, min_prob_edge, block_server_hours, skip_unproven_only, sl_atr/tp_atr. Risk and EA limits are not on it.
  - `policy_side()` is the single decision rule used by both live `_decide()` and the evaluation, so they can't drift apart.
  - `stats()["requests"]` keeps every request's votes, probabilities, strategies, trend and outcomes by geometry.
    `_ref` grading also simulates the geometries of the champion and active challengers (`geo` in the grade entry).
  - `evaluate_challenger()`: forward-only (request ledger ts ≥ challenger ts), paired with the champion, daily sums of
    the difference, t-statistic.
  - `update_challengers()`:
    - promote when days ≥ 20, requests that differ ≥ 20, and t ≥ inv_phi(1 − 0.05 / challengers ever tried)
    - retire when t ≤ −2 after 20 days, or after 60 days with no clear difference
  - Ledger kinds `challenger` (add / ready / promote / retire) and `champion` (params, from). `revert_champion()`.
    `auto_promote` is on by default; off = status `ready`, waiting for `--promote`.
  - Research: `CHALLENGER: key=value, ... | reason` line, parsed by `parse_challenger`, added in `apply_research`.
    The research prompt shows the champion, challengers and menu (system-improvement only, never trade prompts).
  - Own-feedback A/B: `feedback_on(req_id)` (hash, half of requests) → `learning_context(feedback=True)` adds the AI's OWN
    record only. Logged as `feedback` on each prediction; `splits()` shows `feedback:on/off`.
- **ai_bridge.py:** `--champion`, `--challenge JSON`, `--promote ID`, `--retire ID`, `--revert`; champion events logged as warnings.
- **Tests:** 59 pass, including full promotion and retirement scenarios over 25 simulated days.
- **Still my advice to the user:** never show AIs each other's scores or votes. That kills the independence the 2-of-3 vote needs.

## v6: ideas taken from open source (user asked to check HKUDS/AI-Trader and others)
HKUDS/AI-Trader is now a social / copy-trading platform for agents (ai4trade.ai), not the benchmark from the paper.
- **Taken:**
  - provider cooldown with doubling on rate limits (from `service/server/price_fetcher.py`) → `Bridge.paused()` /
    `note_result()`, config `cooldown.*`; the fallback is used directly while the primary is paused
  - research-style data export → `--export DIR` (`export_csv`)
- **Already equivalent in TriVote:**
  - server-side price guard (it rejects client prices; TriVote takes prices from the EA, never the AI)
  - stable hash A/B assignment with exposure logging
  - drawdown limits
- **Rejected:**
  - its signal-quality score (keyword heuristics: "because", "risk" → higher score)
  - "collective intelligence" debate and copy trading (conformity / correlated errors)
  - its news snapshot from Alpha Vantage NEWS_SENTIMENT + LLM summary: a possible future source for the "structured news"
    open item, but it needs an API key
- **Also considered, from memory, not re-checked this session** (Freqtrade "protections"):
  - CooldownPeriod, StoplossGuard and MaxDrawdown are already covered (cooldown, loss streak + daily stop, drawdown halt)
  - LowProfitPairs (lock a losing pair) rejected: noise-chasing at these sample sizes
- **Tests:** 63 pass (`tests/test_bridge.py` added: pause, doubling, reset, fallback-while-paused, export).

## v7: proposals for cross-agent judging + fixes from Gemini's audit
- The owner asked for a suggestion that other agents can judge. See `proposals/`:
  - `README.md`: index of the Claude / Codex / Gemini proposals and facts checked
  - `claude.md`: my proposal
  - `JUDGING.md`: weighted rubric and scorecard
  - `judgements/`: where judges write
- Branches found: `codex/trivote-long-term-proposal` (a839e8b, document only) and `gemini-v3-arm` (a2d9765, audit + v3 code,
  28 tests pass).
- **Gemini CLI personal accounts dead since 18 Jun 2026** (confirmed). Use a paid key via `providers.gemini.env`, `agy`, or Gemini's API providers.
- Fixed (found by Gemini's audit, still present here), with tests in `tests/test_bridge.py`; 67 tests pass:
  - echoed template parsed as BUY (`DECISION_RE` now rejects "BUY or …", "BUY/…")
  - gold thousands separators (`to_price`)
  - suffixed-symbol biases dropped (`record_biases(known=…)`)
  - process-group kill on timeout
  - Claude `Read(./**)` only
  - EA: no new entry after a failed opposite close

## v8: adaptive layer (owner: "not a single strategy - an intelligent system with ML, RL and smart LLMs")
- **`bridge/adaptive.py`** (pure Python):
  - `compute_features` (H1/D1) and `regime_of` (trend × vol)
  - `strategy_signals`: 5 deterministic strategies; the AI vote is the 6th arm
  - `bandit_choice`: contextual Thompson sampling, hierarchical skeptical prior per (arm, regime), reproducible per request
  - `fit_ridge` / `meta_choice`: ML meta-model predicting net R per candidate from direction-signed features + AI probabilities
- **learning.py:**
  - `adaptive_view()` runs inside `decide()` and records a `features` ledger entry (regime, feats, strat, vote, ai, bandit, meta)
    before the outcome
  - `stats()` builds `arms`, `arms_reg` and `src_streams` from `_ref` outcomes (episodes, per regime)
  - `meta_samples` / `meta_weights` (≥ 150 samples, refit every 25)
  - champion menu `decision_source` (vote / bandit / meta); `policy_side` handles it
  - live: fixed geometry when no AI levels exist; explore_mult 0.5 while bandit P(edge) < 0.8
  - `seed_adaptive_challengers()` called once in `Bridge.run()`
  - analytics ADAPTIVE LAYER
- **EA:** D1 export 60 → 300 bars (volatility percentile).
- **Tests:** 75 pass (`tests/test_adaptive.py`: signals, features, bandit learns the better arm per regime and swaps when roles swap,
  explores without data, avoids losers, ridge recovers a planted +0.4R relationship, end-to-end view → grade → arms, bandit
  as champion trades strategy signals at exploration size with fixed geometry).
- **Not done:**
  - meta-model as a classifier with calibration
  - bandit sizing beyond the explore/full split
  - more strategies / per-symbol arms
  - offline walk-forward pre-training of strategies on years of history (the P3 lab)

## v9: stacked strategy library (owner: "why only 5 strategies, why not multiple stacked")
- `adaptive.py`:
  - 14 strategies in 4 families (trend / breakout / reversion / levels)
  - 3 stacked arms (stack2 / stack3 / stack_ai) via `all_candidates()`, plus the AI vote: 18 arms
  - `FAMILY` map; bandit hierarchy family → arm → arm-in-regime (`posterior`, `arm_posterior(vals_family)`)
  - meta-model features add RSI, tsmom, strategies-for / against (stacking) and family one-hots (instead of 18 arm one-hots,
    so the ridge stays stable)
  - D1 strategies (tsmom_d1, donchian_d1) fire only on the first H1 bar after a D1 close (`_d1_new`). Without this they
    fired on every H1 bar and inflated stack counts (found in a frequency check)
- learning.py:
  - arms, families and meta samples come from `A.all_candidates`; `stats()["families"]`; arms_table shows families
  - meta_choice skips when the fitted weights have an older feature length (auto-refit)
- Frequency check on a realistic clock: single strategies fire on 1-13% of H1 bars, stack2 ~9%, stack3 ~3%.
- Tests: 79 pass.

## Judgement calls (check that you agree)
1. Drought mode stays **off**; if enabled it's a 0.25× slice tracked as `_drought`.
2. Limit inputs can only tighten (`HARD_*` #defines).
3. The v3/v4 EA refuses entries with a v2 bridge (no heartbeat).
4. Brier event = ±1.5 ATR first touch from the bid. "Ambiguous" is excluded from the Brier stream.
5. Default decision TF stays **M15**: H1 is an inference to test, so the `@H1` shadow is there to decide it with data.
6. `InpChartsMode` defaults to **A/B alternate**, since images are unproven and this halves image cost.
7. Unproven strategies get **half size**, not zero (zero would stop them ever collecting evidence).
8. Tier-1 detection is by event-name keywords; it may need tuning per broker's calendar names.

## NOT done (still open)
- **Schema-enforced output** (`--json-schema` / `--output-schema`). Untestable here, and Gemini has no equivalent; regex + abstain-on-invalid kept.
- **Self-consistency sampling** on borderline votes (triples cost); **blind-read vs position-management** two-phase prompt.
- **Tool-less news-reader step** and **corroboration from disjoint sources** for news-driven trades.
- **Isotonic recalibration** of probabilities; Brier reliability/resolution decomposition (only a 5-bin table so far).
- **Sleeping-experts Hedge** shadow weights (shrinkage shadow only); **ADWIN**; **Thompson sampling** for probation.
- **Brief on/off A/B** (the brief is simply not sent); **regime split by ATR**; JPY risk-off sizing; **D1 trend as a mandatory filter**
  (measured via the "with/against D1 trend" split instead, so it can be switched on with evidence).
- **Ledger growth:** ~20 ledger lines per request now (≈ 3 MB/day at 4 symbols on M15). Replay is O(n). After some months
  consider snapshots or yearly rotation.
- **Not verified against real CLIs:** the JSON field names (`modelUsage`, `stats.models`), Codex's `model:` header, `--version`
  output, and whether `WebFetch(domain:...)` matches subdomains beyond `www.`. Run `python3 ai_bridge.py --check` and `--test` on the VPS.

## Suggested next steps
1. User compiles the EA (F7) and runs v4 EA + bridge on **demo with `InpDryRun=true`**. Check the chart comment's "Risk:" line,
   `python3 ai_bridge.py --check` (versions) and `--test` (models).
2. After a few weeks: `--scores` (H1 shadow vs M15, charts vs numbers, permutation p, correlated errors) → decide H1 / numbers-only.
3. Then the open items above.
