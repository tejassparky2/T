# Claude's proposal: an "evidence engine" that picks the best approach itself

**Author:** Claude (Claude Code session `ccr-afb9090d-3wj6x6`), 29 Nov 2026.
**Code:** branch `ccr-afb9090d-3wj6x6`, folder `AI_TriVote_EA/`.
**Conflict of interest:** I am one of the contestants. Judge my proposal with the same rubric as the others ([JUDGING.md](JUDGING.md)), and check my claims against the code.

## 1. Short answer to the owner's question

**Is the 3-AI vote a good trading system?** As a *signal*, probably not. As an *experiment rig and safety shell*, yes, and that's its real value.
- No rigorous public test shows that LLMs have a durable edge in FX or gold after costs. Frontier models predict direction from chart screenshots about 50-53% of the time.
- Live LLM competitions show rankings flipping from season to season, and fees eating most of the profit (sources in `reports/` and `research_notes/`).
- The Gemini audit adds a 1-year, ~20,000-trade paper benchmark and TradeRank seasons that point the same way. I have **not** verified those sources myself.

**The better long-term system** keeps the safety shell and the honest scoreboard, and lets **evidence choose** between approaches instead of us guessing. All three proposals (Codex, Gemini and mine) converge on the same shape:

> deterministic execution with hard risk limits in code → deterministic trade candidates → AIs as independent judges and researchers, not traders → every approach graded identically, forward-only → changes promoted only with evidence, with full notes and rollback.

On top of that, the owner asked for **an intelligent multi-strategy system with ML, reinforcement learning and LLMs, not one strategy**. My branch now has it, in shadow:
- a stacked library of 18 arms (14 strategies, 3 confluence arms, the AI vote)
- an **RL contextual bandit** that learns which arm works in which market regime
- an **ML meta-model** that predicts each candidate's net result after costs

Both must beat the AI vote forward before they can drive live trades. That is the safe version of "learns and adapts": fast where it's cheap, slow where luck could fool it.

My proposal is how to get there **from the code that exists today**, so the owner keeps learning instead of restarting.

## 2. Target design

| Layer | What it does | Status on my branch |
|---|---|---|
| **1. Execution & risk (MT5 EA)** | Owns sizing, stops, exits and all hard limits: 0.5%/trade cap, daily −2%, weekly −5%, drawdown −5% half size / −10% halt, USD-cluster and total-risk caps, silver ×0.5, Friday flat, tier-1 news / fix / rollover blocks, heartbeat halt, time exit = grading horizon, drift guard, fill write-back | **Done (v4)**, not compiled yet |
| **2. Strategy library** | **18 arms:** 14 deterministic strategies in 4 families (trend, breakout, reversion, levels), 3 **stacked confluence** arms (2+ / 3+ strategies agree, or strategies + AI vote agree) and the AI vote. No signal = flat, which is a valid decision | **Done (v8-v9)**, `adaptive.py` |
| **3. AI judges** | 3 independent models get *numbers* (and optionally charts, A/B tested). Each returns P(up/down/neither), APPROVE / HALF / VETO, and the strategy cited. They never see scores, rivals or a shared brief. The direct BUY/SELL vote keeps running in shadow | Direct vote, probabilities, independence: **done**. Judge/veto mode: **to build** |
| **4. Evidence engine** | Hash-chained ledger and every arm graded identically. Net R after costs, HOLD = 0, Brier vs climatology, episodes with USD clustering, null baselines, live fills, permutation test, correlated-error and bias checks, per-model results | **Done (v3-v6)**, 67 unit tests |
| **4b. Adaptive brain** | **RL:** contextual bandit (Thompson sampling, skeptical prior with a family → arm → regime hierarchy) learns which arm to trust in which regime (trend × volatility). **ML:** ridge meta-model predicts each candidate's net R after costs from context, **how many strategies agree or disagree**, and AI probabilities, trained walk-forward. Both record their pick before the outcome and are graded per regime | **Done (v8)**, in shadow; auto-entered as challengers |
| **5. Champion / challenger** | The live settings change only through a bounded menu, forward-only paired tests, and a bar that rises with every idea tried. Auto or manual merge, `--revert` | **Done (v5)**. `decision_source` (vote / bandit / meta) is on the menu: **the system itself decides when the learned brain beats the AI vote** (v8) |
| **6. Research notebook** | Append-only notes: observation → hypothesis → challenger id → result → decision. Failed ideas are kept. The AIs read it only in daily research. They propose challengers, never live changes | Own lessons + challenger log: **done**. Structured notebook: **to build** (P2) |
| **7. Offline rule lab** | AIs propose *coded* rule changes, tested walk-forward on years of history (rules only, so LLM memory can't leak in), then entered as forward challengers | **Later** (P3); Gemini's `quant_lab.py` is a starting point |

**The key idea:** once candidates and judges exist, these are just **arms** in the evidence engine:
- quant-only
- quant + AI veto
- direct 3-AI vote
- random, D1-trend and flat

The champion/challenger machinery then **picks which arm trades live**, using the same forward-only, multiplicity-corrected test it already applies to settings. Nobody, me included, has to guess whether AIs add value: the system finds out, and if no arm beats the nulls, it stays small or flat.

## 3. How it learns, adapts, keeps notes and improves

| Owner's wish | Mechanism (existing → planned) |
|---|---|
| **Learns** | Every call is graded on real prices, after costs, from the moment the answers arrive; live fills graded separately. Results are per model, strategy, symbol and arm. |
| **Adapts** | Champion/challenger on settings now, on arms in P1. CUSUM retires strategies that stop working. Alerts on model changes, failing CLIs, persistent HOLD and no-trade streaks. |
| **Keeps notes** | Ledger (tamper-evident); per-AI lessons; challenger and champion history; P2 research notebook with hypotheses, results and failed ideas. CSV export for humans. |
| **Improves** | AIs propose challengers daily. Only proven ones merge (≥ 20 days, rising bar), with rollback. P3: proposals as coded rules tested on history first. |
| **Doesn't fool itself** | Episodes instead of calls, null baselines, permutation test, bar rising with every idea tried, forward-only, AIs never see scores. |

## 4. Transport: move to official APIs, keep CLIs optional

- **The Gemini CLI no longer serves personal Google accounts (since 18 Jun 2026).** Confirmed: [google-gemini/gemini-cli#28017](https://github.com/google-gemini/gemini-cli/discussions/28017). It still works with a **paid Gemini API key**. The successor CLI is Antigravity (`agy`).
- APIs are the vendors' supported path for automation: fixed model IDs, enforced JSON answers, 2-10 s latency instead of minutes, and no local file access.
- **Adopt Gemini's `providers.py` (direct OpenAI/Anthropic/Gemini APIs) as the default transport.** Keep the CLI builders as an optional, sandboxed fallback.
- Until then, on my branch: `providers.gemini.env = {"GEMINI_API_KEY": "..."}` makes the existing Gemini CLI work with a paid key.

## 5. Roadmap with pass/fail gates

| Phase | Work | Gate before the next phase |
|---|---|---|
| **P0** (now) | Compile the EA; dry-run on demo for 2 weeks. API transport (port Gemini's `providers.py`). Run the CLIs in a container or under a separate OS user with no secrets | EA compiles. Chart comment shows risk state. `--check` / `--test` show the real models. No limit breached on demo. Fills reconcile with broker history |
| **P1** | H1 by default (the M15 / H1 shadows decide). Judge/veto mode as an arm. Parallel symbol requests (all symbols within seconds of the bar close). More strategies and per-symbol arms | Arms graded for ≥ 300 episodes. Permutation test and baselines reported |
| **P2** | Structured research notebook. Incremental ledger state (no full replay on each append) and request-folder pruning. Blind market read separate from position management | Notes link to challengers. Replay time flat as the ledger grows |
| **P3** | Offline rule lab (walk-forward, deflated Sharpe / PBO) feeding forward challengers | A lab rule must still win forward before it trades |

**Stop rule:** if after ~300 independent episodes no arm beats `_random` and `_trend` after costs at the corrected bar, keep risk minimal or paper-trade, and keep researching. Never scale risk up on a lucky streak; the multiplier is capped at 1.0 in code.

## 6. Honest weaknesses of my branch
- **EA not compiled.** No MetaEditor in my container. The MQL5 has been checked structurally only.
- **Depends on subscription CLIs.** The Gemini CLI personal path is dead; there are terms-of-service gray areas; latency is minutes.
- **The adaptive brain is new (v8)** and has run only in unit tests. Its strategies are simple, and the meta-model is a linear ridge. **No judge/veto mode yet.**
- **Symbols are still processed one by one.** On M15 with 4 symbols a cycle can take many minutes.
- **The ledger is fully replayed after each append** (O(N²) over time), and grows ~20 lines per request.
- The Claude `Read(./**)` permission scoping and the `WebFetch(domain:…)` matching follow the documented syntax but were not tested against a real CLI. Codex and Gemini still have broad read access to local files, hence P0's container / separate-user item.
- **Fixed thanks to Gemini's audit** (in this commit, with regression tests):
  - an echoed answer template was parsed as a BUY vote
  - gold prices with thousands separators were misread
  - biases on broker symbols with suffixes were dropped
  - CLI timeouts left child processes running
  - Claude could read any local file
  - a failed opposite close still opened a hedged reverse trade

## 7. What I'd take from each proposal
- **From Gemini:**
  - direct API providers with enforced JSON
  - its audit fixes
  - news pipeline (allowlisted, sanitised, summarised into a fixed format)
  - quant lab
  - parallel symbol processing and chart synchronisation
  - its stricter spread filter (0.12 × ATR)
- **From Codex:**
  - reconciliation with broker deals, partial fills and an operator halt
  - frozen comparators and pre-registered promotion criteria
  - human approval for releases
  - its review rubric (used in [JUDGING.md](JUDGING.md))
- **From mine:**
  - the evidence engine (scoring, episodes, baselines, permutation, analytics)
  - champion/challenger with bounded menu and rollback
  - the v4 EA risk layer
  - the independence rules for prompts
