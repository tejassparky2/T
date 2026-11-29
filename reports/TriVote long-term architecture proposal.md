# Adaptive multi-strategy trading architecture for TriVote

**Let a learned policy decide which strategy to use, when to switch, and when to stay flat.** The target is an adaptive trading system with machine learning for market state and strategy selection, reinforcement learning for decisions with consequences over time, and LLMs that maintain research memory and propose better policies. MT5 enforces broker execution and portfolio limits. Fixed trading rules are controls for measuring the value of adaptation.

## How the system chooses trades

| Layer | What it learns or does |
| --- | --- |
| Market state | Estimate the current regime and uncertainty from point-in-time volatility, trend strength, spread, session, recent returns, and scheduled events. Check whether past estimates were calibrated. The same symbol can behave differently across sessions and regimes. |
| Strategy library | Start with a small set of distinct candidates, such as trend continuation, mean reversion, breakout, and flat. Each has a version, an eligibility rule, expected holding behavior, and evidence by regime. Over time the system can add, alter, or retire candidates through trials. |
| ML policy | Learn the distribution of after-cost outcomes for each eligible strategy from the market state and portfolio context. Rank strategies using expected net return, downside, and confidence. Select a strategy only when its estimated advantage and available evidence justify a trade. |
| RL policy | Learn how earlier decisions change later choices. In research, compare bounded decisions such as enter, hold, reduce, or flatten. When portfolio state matters, the policy can favor a sequence of actions that handles it better than isolated trade-by-trade scoring. |
| LLM agents | Produce timestamped, structured assessments of material events, investigate mistakes, retrieve relevant prior notes, and propose new features, strategies, or tests. Evaluate the marginal value of each role. Three directional votes remain one challenger. |
| MT5 controls | Check fresh quotes, calendar, exposure, margin, sizing bounds, stops, deadlines, and operator halt. Reconcile broker-confirmed fills and exits, including partial fills and fees. These controls apply to every strategy and policy version. |

A regime estimate is a probability, with room for uncertainty. For example, the selector may favor trend continuation in a regime where that candidate has validated evidence, then favor mean reversion or stay flat as conditions change. The proposed learning system chooses among eligible strategies. The approved execution limits apply regardless of that choice.

## Train the selector and RL policy

1. **Build the supervised baseline first.** Fit a simple regularized model and compare it with a gradient-boosted model and equal strategy weights. Use features available at the decision timestamp. Predict return and downside after spread, slippage, commission, and relevant financing. Start on one liquid symbol and a manageable decision cadence such as H1 to establish the data pipeline. Add instruments or faster cadences as separate experiments.
2. **Test a contextual bandit for strategy selection.** Use it first in episodes where each decision starts flat and ends under fixed exit rules. At each eligible opportunity it selects a strategy or abstains. Only settled rewards update the learner. Log available actions, the selected action, the probability assigned to it, any execution veto, and the observed outcome. Measure overlap with the candidate policy before using off-policy estimators. Deterministic historical logs offer limited evidence about actions they rarely or never took. Use broker-tick replay as a modeled comparison and gather controlled exploration data in paper or demo. [Doubly robust policy evaluation](https://arxiv.org/abs/1103.4601).
3. **Add offline RL for sequential decisions.** Include inventory, time in position, unrealized P&L, prior actions, spread, and portfolio exposure in the state. Use a small action set with an execution mask. Reward after-cost changes in marked portfolio value and track drawdown and tail loss alongside reward. Train conservative candidates such as CQL or IQL on logged trajectories and compare them with supervised selection, the bandit, and fixed exit rules. Check coverage of states and actions and reject unsupported actions. Use real broker observations to check simulated fills. Exploration belongs in replay and demo. [Conservative Q-Learning](https://arxiv.org/abs/2006.04779), [Implicit Q-Learning](https://arxiv.org/abs/2110.06169).

At runtime the approved policy can switch among tested strategies as new observations arrive. In research, learners can update their parameters from settled outcomes and produce new checkpoints. Freeze the policy, update rules, and feature definitions for each evaluation. Each replacement checkpoint competes against the current policy using a fresh forward holdout. On drift, low coverage, or degraded broker execution, pause the affected candidates and collect evidence for a replacement. Keep the previous accepted version and a flat fallback.

## Give LLMs durable research memory

- **Record every opportunity and outcome.** Store the snapshot, candidate actions, regime probabilities, costs, policy and model versions, execution decision, and confirmed result. Keep skipped trades and missing provider replies in the opportunity count.
- **Write structured notes after outcomes settle.** Give each note a UTC timestamp, evidence links, policy version, affected decisions, observation, hypothesis, and proposed test. Record negative results and link corrections or superseding findings. Retrieval should surface relevant failures as well as successes.
- **Use notes to change experiments.** An LLM can hypothesize that a strategy underperforms when spreads widen in a certain session. It proposes a measurable filter with a comparator, scope, and expected benefit. The system tests that filter under the same execution assumptions. Approved structured findings can become features or policy inputs. Free-text notes and raw web content stay in the research environment.
- **Test the contribution of the LLMs.** Run the same learned selector with and without a structured LLM signal. Compare event interpretation, abstention, research quality, and after-cost outcomes. Measure whether additional agents contribute independent information. Use the notebook to improve later proposals even if a model adds no value at decision time. [AQuA research-agent preprint](https://arxiv.org/abs/2608.12841).

## Compare the agent proposals and release in stages

| Question | Evidence reviewers should ask for |
| --- | --- |
| Does it choose intelligently across regimes? | Compare flat, the strongest fixed strategy, equal weights, supervised selection, contextual bandit, offline RL, and LLM-assisted versions on the same broker data. Inspect results by regime, including rare ones and periods with weak coverage. |
| Does it add an edge after costs? | Paired net portfolio return per eligible session, drawdown, worst day, turnover, exposure, and measured provider latency and costs. Stress spread and slippage. Use time-ordered training and test windows, account for overlapping outcomes with day blocks, and report uncertainty and all material trials. |
| Is its improvement process reproducible? | Versioned policy and data, point-in-time features, proposed and executed actions, settled rewards, failed hypotheses, an independent forward holdout, and rollback conditions. |
| Can it execute safely? | MetaEditor compilation, Strategy Tester replay with recorded decisions, demo fill reconciliation, stale data and restart tests, and enforceable limits and halt behavior. |

Build the first vertical slice around several candidate strategies, a supervised selector, a forward recorder, and an LLM research notebook. Add a demo bandit once feedback can be trusted. Test offline RL for sequential position decisions against the stronger simpler policy. Approve a candidate only when the prospective comparison supports a meaningful improvement under normal and stressed costs. If a result is inconclusive, record what failed and keep collecting evidence.

Reviewers can mark each component **adopt**, **test in shadow**, or **defer**, with the most important supporting result and the test that could change their decision. Reuse strong modules across proposals. [Gemini implementation for comparison](https://github.com/tejassparky2/T/pull/2), [Original TriVote research](https://github.com/tejassparky2/T/pull/1), [Probability of Backtest Overfitting](https://escholarship.org/uc/item/4w1110bb).

This is an architecture proposal. The long-term trading edge remains a question for TriVote's own broker-aware forward evidence. [HKU FX evaluation](https://www.hkubs.hku.hk/aiel/report/En_Agentic%20Trader%20Short%20Report.pdf).
