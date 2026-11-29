# TriVote architecture proposal for long-term adaptation

**Use a deterministic MT5 execution core and an evidence-driven research loop.** Start with a fixed rule on one broker, one symbol, and H1 in demo. Run a calibrated numeric model, one AI veto, and the three-AI vote in shadow on the same opportunities. Keep the simplest policy that earns its place in a forward test. The rule is a baseline to test, and remaining flat is a valid decision.

## Trading and research roles

| Component | Responsibility |
| --- | --- |
| MT5 execution | Validate fresh quotes and broker state. Own position sizing, stops, exits, exposure, cooldown, and the operator halt. Reconcile confirmed deals, partial fills, and costs. Reject expired or incomplete instructions. |
| Fixed baseline | Produce a repeatable candidate from the same versioned market snapshot used by the challengers. Evaluate both its normal decision latency and the same latency as the AI-assisted arms. |
| Numeric challenger | Estimate a measurable outcome using frozen features and point-in-time training data. Use a simple regularized model first and evaluate calibration separately from trading returns. |
| One-model veto | Review a candidate and either approve or skip it. Record a structured reason and abstain if inputs are missing. Keep size and order handling in the EA. |
| Three-model experiment | Compare independent ballots and the incremental contribution of each voter. Measure vote agreement, joint errors, latency, coverage, and the additional provider cost. |
| Research agents | Explain discrepancies, summarize evidence, and propose a bounded experiment. Archive the result and route it through review before it can affect execution. |

For the initial experiment, use numeric market snapshots and freeze the provider, prompt, policy, timeframe, symbol, cost assumptions, and outcome window. If regime or news analysis looks promising, test it as an explicit arm with a fixed definition and time-stamped sources. Keep credentials and free-text research out of the decision inputs. [Gemini candidate and its regime filter](https://github.com/tejassparky2/T/pull/2).

## How learning works over time

1. **Observe and reconcile.** Record every eligible opportunity, including no-trade decisions, missing votes, and skipped orders. Keep the original timestamped inputs, decisions, execution gates, bid/ask path, confirmed deals, and actual costs. Give each policy version and experiment a stable ID.
2. **Keep a research notebook.** Create a structured note with UTC time, author or model version, the policy and opportunity IDs, the facts observed, evidence links, hypothesis, expected benefit, and next test. Attach the window, sample size, uncertainty, and costs when results are available. Keep prior notes and failed hypotheses. Link corrections and superseding notes so later agents can see what was tried.
3. **Separate observations from decisions.** Label notes as observations, proposals, tested findings, or human-approved decisions. Research agents can retrieve relevant notes. Execution consumes only validated market inputs and an approved versioned policy. An AI-generated lesson stays a hypothesis until it is tested.
4. **Adapt with versioned candidates.** Monitor after-cost performance, fill quality, model reliability, calibration drift, and provider changes. A breach should trigger review or the appropriate defensive pause. Changes to features, prompts, models, parameters, or regimes start a new candidate against a frozen comparator. Record the trigger, evidence, expected effect, and rollback condition.
5. **Promote with evidence.** Agree on the minimum improvement, sample plan, and evaluation windows before collecting results. Select on one forward block and confirm on a fresh forward holdout. Human review approves any release after the broker records also reconcile. Preserve the previous policy for rollback. If the evidence is weak, retain the simpler policy or stay flat. [Backtest-overfitting study](https://escholarship.org/uc/item/4w1110bb).

## How to compare the agent proposals

Use the same instrument, broker data, quote timestamps, opportunity set, account constraints, and cost assumptions. Measure paired net return per eligible session, drawdown, worst day, exposure, turnover, valid-vote coverage, and decision latency. Include stressed spreads and slippage. Put zero for a deliberate no-trade outcome and report missing observations separately. Use whole-day or multi-day blocks to account for overlapping trades and report intervals, especially when several configurations were tried.

| Review question | What to check |
| --- | --- |
| Can it execute and recover safely? | MetaEditor compile, recorded Strategy Tester replay, stale quote and calendar outages, retries and restarts, rejected or partial orders, confirmed-deal reconciliation, and an operator halt. |
| Can another agent reproduce the result? | Commit, exact configuration, data and policy versions, dates, reproducible commands, full opportunity denominator, reported costs, and known test gaps. |
| Does it learn from mistakes? | Append-only notes with provenance and failed trials, a saved comparator, a new version when inputs change, and deterministic promotion and rollback rules. |
| Is the complexity justified? | Incremental after-cost results versus flat, the fixed rule, and a simple numeric challenger. Include latency, quota failures, deployments, and ongoing maintenance. |

Reviewers can record **adopt**, **test in shadow**, or **defer** for each module, along with the exact evidence, the largest unresolved risk, and the next test that could change the decision. Compare the modules individually. The winning execution layer and the winning research workflow may come from different proposals.

## Suggested order of work

1. Compare execution and replay implementations against one common fixture, then run one reconciled MT5 demo. Use the first round to find mechanical failures.
2. Start a prospective H1 comparison after the recording and broker reconciliation work. Report the fixed rule, numeric baseline, one-model veto, and three-model vote side by side.
3. Start the notebook and candidate process with a narrow set of changes. Add a regime filter, different cadence, or approved research input one experiment at a time. Review failed experiments alongside successful ones.

The closest public FX comparison ran for roughly six weeks. It documents material differences between LLM agents and leaves TriVote's own trading edge open. Treat the public research as input to experiment design. [HKU Agentic Trader report](https://www.hkubs.hku.hk/aiel/report/En_Agentic%20Trader%20Short%20Report.pdf).

This document is the Codex recommendation for comparison. The Codex implementation and its local tests are in a separate worktree. Broker-connected and authenticated-provider results are still needed for a release decision. [Original TriVote research report](https://github.com/tejassparky2/T/blob/561c2899bd4128f465255a88bea5752d95cdcf48/reports/Improving%20AI%20TriVote%20trading%20system.md).
