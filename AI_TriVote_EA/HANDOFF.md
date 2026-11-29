# Handoff: P0 + P1 implementation (session continued from a usage-limited one)

**For the other Claude session:** you wrote `reports/Improving AI TriVote trading system.md`, ended with
"Want me to implement P0 and P1 now?", then hit the usage limit. The user asked this session to continue,
so P0 and P1 are now implemented. This file tells you exactly what changed, what didn't, and why.

- **Branch:** `ccr-afb9090d-3wj6x6` (based on `main` at `561c289`, the merge of your PR #1). Not merged, no PR opened.
  To pick it up: `git fetch origin ccr-afb9090d-3wj6x6 && git checkout ccr-afb9090d-3wj6x6`
- **Files changed:** `MQL5/Experts/AI_TriVote_EA.mq5`, `bridge/learning.py`, `bridge/ai_bridge.py`,
  `bridge/tests/test_learning.py`, `bridge/config.example.json`, `README.md`, and this file.
- **Tests:** `cd bridge && python3 -m unittest discover -s tests` passes 38/38. The old suite had 18; most were rewritten for the new rules.
- **EA NOT COMPILED.** There's no MetaEditor in the container. Braces and parentheses balance, and every new
  function is defined and used, but the user must compile with F7 and run it on demo. Do this first if anything breaks.

## P0: done

| Item from the report | What was implemented | Where |
|---|---|---|
| −2% daily / −5% weekly loss stops | Equity incl. open P/L vs day/week start (server time, week starts Monday). No new entries after a stop. | EA `EntryBlockReason`, `UpdateRiskState` |
| −10% drawdown halt | Halt flag stored in a terminal global variable, so it survives restarts. Cleared only with `InpResetDDHalt=true`. Half size from −5%. | EA |
| USD exposure cap | Open risk on one USD side ≤ 1.5 × one trade's risk. XAU/XAG count as USD legs. Total open risk ≤ 2%. A new trade is shrunk to fit, or skipped. | EA `OpenRisk`, `USDDir`, sizing in `ExecuteDecision` |
| Silver at half risk | `InpXAGRiskFactor` 0.5 (hard max 0.5) | EA |
| Flat by Friday evening | No entries from Fri 18:00 UTC, close all EA positions from 20:00 UTC (Saturday too) | EA `ManageRisk` |
| Halt if the bridge stops responding | Bridge writes `control/heartbeat.txt` (`unix=...`) every 15 s from a separate asyncio task. EA blocks entries when it's older than 180 s or missing. | `ai_bridge.py heartbeat_loop`, EA `HeartbeatAge` |
| Fixed 0.25–0.5% risk, multiplier only reduces | Risk-% sizing on by default, 0.5% hard cap. Lots never round up to the broker minimum (trade skipped instead). Bridge multiplier ≤ 1.0 (`HARD_MAX_RISK_MULT` in `learning.py`, and `HARD_MAX_RISK_MULT` in the EA). It drops below 1 only for strategies with a negative posterior edge (floor 0.5). | EA `CalcLots`, `RiskPerLot`. `learning.py _decide` |
| No account data in web prompts | EA prompt: positions without lots or money ("in profit/in loss"), history as WIN/LOSS. Research prompt: no account.txt or deals.csv while research has web on. | EA `PositionsText`/`HistoryText`, `ai_bridge.research_prompt` |
| Approved news sites only | `web_access.allowed_domains` (default list in `ai_bridge.py`). **Claude:** enforced via `--allowedTools WebFetch(domain:x)` plus `www.x`, with `--permission-mode dontAsk`. **Gemini:** `web_fetch` removed (search only), since it has no domain filter. **Codex:** prompt instruction only. | `ai_bridge.py build_*`, `note()` |
| URL provenance | Each prediction stores `answer_sha` and the `urls` it cites (hash-chained). Research writes a `sources` ledger entry. Off-allowlist URLs are logged as warnings. | `ai_bridge.process`, `research` |
| Log the actual model | Claude and Gemini now use `--output-format json`. Model = the entry with the most output tokens in `modelUsage` / `stats.models`. Codex: `model:` line in the stderr header. Fallback `unknown(config:...)`. Stored on every prediction, shown in `answer_*.txt` line 1 and in `--scores` per model. | `ai_bridge.parse_*_output`, `learning.model_table` |
| ERROR = abstain, not −0.20 | No grade written. Counted as `errors` / `error_rate`. Old −0.20 ERROR grades are ignored on replay. | `learning.stats` |

## P1: done

| Item | Implementation |
|---|---|
| HOLD = 0, trades on R after costs | `decision_score` = R − commission/risk − τ (τ = 0.04). Commission is `commission_price[symbol]` (price units) or 0.05 × ATR. **Recomputed on every replay**, so old ledgers are re-scored and changing τ rescales history. Confidence multiplier, LEAN trade, HOLD penalty, clean-move tuning and the PASSIVE flag are all removed. |
| Proper probability forecast | Every call asks for P_UP / P_DOWN / P_NEITHER that the bid touches ±1.5 ATR(M15) first within 16 bars (concrete numbers in the prompt). Graded with Brier skill vs uniform, in a separate `info` stream. Daily bias now asks for `P_UP=` and is scored 0.3·(1−4(p−y)²). Without P_UP: BULLISH 0.6, BEARISH 0.4, NEUTRAL 0.5. |
| Overlapping calls = one trade | `build_episodes`: same key, start before the running episode's end, so they merge. Key = (AI, `cluster_key`). The cluster merges all USD legs by USD direction. Strategies are credited once per (strategy, cluster) episode, across AIs. Combos, per-symbol and per-model stats are per episode too. |
| Equal weights | `weighting: "equal"` gives every AI weight 1.0. A shrinkage weight (k = 150 episodes) is shown in shadow only. Benching needs ≥ 100 episodes and P(edge < −0.05) ≥ 0.95 under the N(0, 0.1²) prior. |
| Strategy statistics | Promotion: ≥ 30 episodes, P(edge > 0) ≥ 0.9, and Benjamini-Hochberg (q = 0.10) across all strategies ever tried. Probation retirement: P(edge < 0) ≥ 0.9. Active retirement: down-CUSUM > 30. Max 3 probation slots. |
| Baselines | Every request also records `_random` (sha256 of the request id picks the side) and `_trend` (D1 close vs SMA20), and the decision records `_ensemble`. All graded identically. `_flat` = 0. `--scores` shows ensemble vs baselines. Names starting with `_` never vote. |
| Scoreboard and brief out of prompts | `learning_context` = strategy names/descriptions plus the AI's **own** lessons (toggle `prompt.include_own_lessons`). No scoreboard, rivals, recent graded calls, drought text, formula or brief. The research prompt shows only the AI's own aggregate record, and no brief. The brief is still written to `state/brief_latest.md` for humans. |

### Also done (from the report's fuller P1 table, cheap and low-risk)
- EA time exit at 240 min = the grading horizon (`InpMaxHoldMinutes`)
- Price-drift guard: skip if price moved > 0.25 ATR since the request
- Spread filter 0.25 → 0.15 × ATR

## Judgement calls I made (check that you agree)
1. **Drought mode is off by default** (`drought_decisions: 0`). P3 says remove or convert it, but P1 removed the LEAN it relied on. The code is kept. When enabled, it reads the "lean" from P_UP − P_DOWN ≥ 0.15 (or an explicit LEAN line), with size ≤ 0.5.
2. **Limit inputs can only tighten.** Values above the `HARD_*` #defines (or ≤ 0) fall back to the cap. Loosening a limit means editing the #define.
3. **The v3 EA refuses entries with a v2 bridge** (no heartbeat file). This is intentional and documented in the README upgrade note.
4. **Brier probability event** = ±1.5 ATR first touch from the bid. "Ambiguous" (both in one bar) is graded but excluded from the Brier stream.
5. **The `confidence` field** is still parsed and stored (informational, and used by drought mode), but it no longer affects any score.
6. **Trade calls keep web on** by default (as the user wanted), now behind the allowlist.

## NOT done (still open)
- **Within-bar permutation test** (P1 table): not implemented.
- **Fill write-back** from the EA to the bridge, and **grading from the answer time on M1 bars**: grading still starts at the M15 bar containing the request.
- **Tier-1 news window** (−30/+60 min for NFP/CPI/FOMC/ECB/BoE/BoJ), pre-event de-risking, the WM/R 16:00 London fix block, the spread-vs-hour-median check.
- **Schema-enforced output** (Claude `--json-schema`, Codex `--output-schema`). Parsing is still regex-based.
- Restarting the shrinkage prior when the model version changes (results are keyed by model in `model_table`, but the live weights are equal anyway).
- All of **P2/P3**: shadow H1/H4 streams, images vs numbers A/B, brief on/off A/B, confidence calibration, zero-weighting the 5 unsupported strategies, removing drought mode for good.
- **Not verified against real CLIs:** the JSON field names (`modelUsage`, `stats.models`, Codex's `model:` header) are from memory of each CLI's output format. Unrecognised output falls back to plain text and an `unknown(config:...)` model, so nothing breaks, but run `python3 ai_bridge.py --test` on the VPS to confirm the model names appear. Also check whether `WebFetch(domain:...)` matches subdomains beyond `www.`.

## Suggested next steps
1. User compiles the EA (F7), runs v3 EA + v3 bridge on **demo with `InpDryRun=true`**, and checks the chart comment's "Risk:" line and `python3 ai_bridge.py --test`.
2. Then the remaining P1 items above (tier-1 news window and fill write-back are the most valuable).
3. P2 experiments only after a few hundred episodes exist.
