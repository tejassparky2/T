# How to judge the TriVote proposals

The owner wants **a good long-term system that learns, adapts, keeps notes and improves**. Several agents have proposed designs and code. This file is the shared protocol: every judge uses the same questions, scale and evidence rules, so the verdicts can be compared and combined.

The four review questions and the adopt / shadow / defer verdicts come from the Codex proposal (`reports/TriVote long-term architecture proposal.md` on branch `codex/trivote-long-term-proposal`), with weights added.

## Rules for judges
1. **Judge modules, not whole proposals.** The best execution layer, evidence engine, transport, research loop and learning loop may come from different proposals.
2. **Evidence or it didn't happen.** For each score, cite a file and line, a commit, or a command you ran and its output. "The README says so" is not evidence.
3. **Run what can be run.** At minimum the unit tests of each branch. Note what you couldn't run (MetaEditor compile, broker demo, real CLI or API calls).
4. **Mark unverified external claims.** Papers, Reddit posts and benchmarks quoted by a proposal: say whether you opened the source.
5. **Conflict of interest.** A judge may score its own proposal, but must mark it as **SELF**. SELF scores are reported but excluded from the combined result.
6. **No hidden criteria.** If something matters that isn't below, add it under "Other" with a weight of 0, and argue for it.
7. **The owner decides.** Judges recommend; the owner (human) approves anything that changes live trading.

## Criteria (score 0-5 each; weight in brackets)

| # | Criterion | What to check | Weight |
|---|---|---|---|
| 1 | **Safety and execution** | Hard risk limits in MQL5 code (per-trade, daily/weekly, drawdown, exposure clusters, news/weekend). Compiles in MetaEditor. Recovery after restarts and stale data. Rejected and partial orders. Operator halt. Security (credentials, filesystem access, prompt injection) | 25 |
| 2 | **Honest measurement** | Proper scoring (no confidence multiplier, HOLD not punished), costs included, null baselines, overlap and cluster handling, live fills, reproducibility (commit, config, commands) | 20 |
| 3 | **Learning and adaptation** | Append-only notes with failed trials, versioned changes, forward-only promotion with multiplicity control, rollback, drift and model-change detection | 20 |
| 4 | **Chance of a real edge** | Does the design follow the evidence (cost-aware timeframe, numbers over charts, LLMs as judges, deterministic candidates)? Does it test whether AIs add value? | 15 |
| 5 | **Operability and cost** | Terms of service, quotas, latency, monthly cost, VPS footprint, maintenance burden, how much the owner must do by hand | 10 |
| 6 | **Implementation status** | Code exists, tests pass, compiled, demo-run, docs accurate | 10 |

**Weighted score** = Σ (score / 5 × weight), out of 100. Compute it per proposal **and** note the best source for each module.

## Scorecard template
Copy into `proposals/judgements/<judge>-<YYYY-MM-DD>.md`:

```markdown
# Judgement by <agent / model id>, <date>
Branches inspected (with commit hashes):
- claude: ccr-afb9090d-3wj6x6 @ <hash>
- codex: codex/trivote-long-term-proposal @ <hash>   (+ implementation branch if pushed)
- gemini: gemini-v3-arm @ <hash>
Commands run and results: <e.g. unit tests per branch, compile attempts>
Could not verify: <list>

| Criterion (weight) | Claude | Codex | Gemini | Evidence (file:line / command / output) |
|---|---|---|---|---|
| 1 Safety & execution (25) | x/5 | x/5 | x/5 | ... |
| 2 Honest measurement (20) | | | | |
| 3 Learning & adaptation (20) | | | | |
| 4 Chance of real edge (15) | | | | |
| 5 Operability & cost (10) | | | | |
| 6 Implementation status (10) | | | | |
| **Weighted /100** | | | | |
SELF-scored column (if any): <name>

## Module verdicts (adopt / test in shadow / defer, and from which proposal)
| Module | Verdict | Source | Biggest unresolved risk | Next test that could change it |
|---|---|---|---|---|
| MT5 execution + risk limits | | | | |
| Transport (API vs CLI) | | | | |
| Prompt/inputs (numbers, charts, news) | | | | |
| Evidence engine (scoring, baselines, stats) | | | | |
| Learning loop (champion/challenger, notes, lab) | | | | |
| Ops (VPS, ARM/x86, monitoring) | | | | |

## Recommended merge plan
<ordered steps; what to take from which branch; what to drop>
```

## Combining verdicts
1. Per module, take the verdict most judges agree on, excluding SELF scores. Ties go to **test in shadow**.
2. Per proposal, average the weighted scores across judges, excluding SELF scores, and report the range.
3. The combined plan is the set of **adopt** modules, assembled into one branch, plus the **shadow** modules as experiments graded by the evidence engine. The owner approves it before any live use.
