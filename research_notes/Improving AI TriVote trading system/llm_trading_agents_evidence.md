# Evidence on LLM-Based Trading Agents and on Look-Ahead / Memorization Bias (as of 29 Nov 2026)

Scope note: every source below was opened during this research session (29 Nov 2026) unless marked "snippet only". Labels: **[PR]** = peer-reviewed venue confirmed; **[WS]** = workshop working notes (light review); **[PP]** = arXiv/SSRN preprint, venue not confirmed; **[IND]** = organizer, industry, lab report or blog. "Older" = 2023–2024 work; "newer" = 2025–2026 work.

## 1. What the main LLM-trading-agent papers propose and report, and how robust the results are

### Takeaway
The 2023–2024 generation of agent papers (FinMem, FinAgent, FinCon, TradingAgents) reported large gains, but on short windows of a few months, on 3–5 hand-picked mega-cap US stocks or crypto, with no transaction costs. Most tested periods that overlap or sit right next to the models' training data. When the papers were re-run over long horizons and wide universes, the gains mostly disappeared (see Section 2). Newer 2025–2026 systems (QuantAgent, ContestTrade, Miyazaki et al.) are still mostly preprints with small or self-selected tests.

### Cited Findings
**TradingAgents (older, Dec 2024; [PP])**
- Multi-agent design with fundamental, sentiment, technical and news analysts, Bull and Bear researchers who debate, a trader, and a risk-management team. arXiv v1 is dated 28 Dec 2024 and the latest is v7, 3 Jun 2025. No peer-reviewed venue is listed, only an oral at a "Multi-Agent AI in the Real World" event — [arXiv abs 2412.20138](https://arxiv.org/abs/2412.20138)
- Test period: **1 Jan – 29 Mar 2024**, about 3 months. Table 1 reports only AAPL, GOOGL and AMZN. Models were gpt-4o-mini and gpt-4o for quick tasks and o1-preview for deep reasoning. Baselines were Buy & Hold, MACD, KDJ+RSI, ZMR and SMA — [TradingAgents v7 HTML](https://arxiv.org/html/2412.20138v7)
- Reported results: AAPL cumulative return 26.62% (Sharpe **8.21**, MDD 0.91%) vs Buy & Hold −5.23%. GOOGL 24.36% (SR 6.39) vs B&H 7.78%. AMZN 23.21% (SR 5.60) vs B&H 17.10% — [TradingAgents v7 HTML](https://arxiv.org/html/2412.20138v7)
- Robustness caveats the authors state themselves:
  - The window is short "due to intensive LLM and tool use", at about 11 LLM calls and 20+ tool calls per prediction.
  - The top Sharpe "exceeds our expected empirical range".
  - No number of runs or seeds and no transaction costs are reported.
  - The text says MDD did "not exceed 2", but AMZN shows 2.11.
  - Source: [TradingAgents v7 HTML](https://arxiv.org/html/2412.20138v7)
- Training-cutoff status: the paper does not discuss cutoffs. The test window starts about 2–3 months after GPT-4o's October 2023 cutoff, so it is nominally post-cutoff but very short. The Oct 2023 GPT-4o cutoff comes from [Lopez-Lira, Tang & Zhu](https://arxiv.org/html/2504.14765v2).

**FinMem (older, Nov 2023; [PP], venue not confirmed)**
- Three modules: Profiling (agent "character"), layered Memory with an adjustable cognitive span, and Decision-making. The abstract claims "leading trading performance in stocks" but gives no figures. v1 is dated 23 Nov 2023 — [arXiv abs 2311.13743](https://arxiv.org/abs/2311.13743)
- Originally reported TSLA Sharpe was **2.679** (annualized return 61.776%) over 2022-10-06 to 2023-04-10. FINSABER's rerun of the same window with GPT-4o-mini got Sharpe **0.927** and cumulative return 19.94%. FinMem "only consistently outperforms for TSLA" — [FINSABER v5](https://arxiv.org/html/2505.07078v5)

**FinAgent (older, Feb 2024; [PR] KDD 2024)**
- Multimodal design: a market-intelligence module takes numerical, textual and **visual data (K-line charts)**. It adds dual-level reflection, diversified memory retrieval, and tool augmentation that encodes expert strategies — [arXiv abs 2402.18485](https://arxiv.org/abs/2402.18485)
- Claims: beats 9 baselines on 6 metrics across 6 stock and crypto datasets, with average profit improvement above 36%, and 92.27% return on one dataset — [arXiv abs 2402.18485](https://arxiv.org/abs/2402.18485)
- Venue: KDD '24, DOI 10.1145/3637528.3671801 — [KDD24 FinAgent PDF](https://personal.ntu.edu.sg/boan/papers/KDD24_FinAgent.pdf), confirmed via search listing.

**FinCon (older, Jul 2024; [PR] NeurIPS 2024)**
- Manager–analyst hierarchy. A risk-control component periodically triggers self-critique, and the updated "investment beliefs" are propagated selectively as verbal reinforcement. Tasks are single-stock trading and portfolio management. The abstract gives no figures — [arXiv abs 2407.06567](https://arxiv.org/abs/2407.06567); venue confirmed at [NeurIPS 2024 proceedings](https://proceedings.neurips.cc/paper/2024/hash/f7ae4fe91d96f50abc2211f09b6a7e49-Abstract-Conference.html)
- FINSABER could not re-run FinCon as a timing strategy because it "is not open-source", so it was used only as a stock selector — [FINSABER v5](https://arxiv.org/html/2505.07078v5)

**StockAgent (older, Jul 2024; [PR] ACM TIST per arXiv comments)**
- An LLM multi-agent *market simulator* of investor behaviour that responds to macro, policy, fundamental and global events. It is not a trading-alpha system. It claims to avoid "test set leakage" by preventing use of prior knowledge about test data. v5 is dated 23 Jun 2026. The abstract gives no quantitative trading results — [arXiv abs 2407.18957](https://arxiv.org/abs/2407.18957)

**FinRobot (older, May 2024; [PP] whitepaper)**
- An open-source four-layer agent platform with "Financial Chain-of-Thought". It reports **no trading backtest results** — [arXiv abs 2405.14767](https://arxiv.org/abs/2405.14767)

**QuantAgent (newer, Sep 2025; [PP])**
- Indicator, Pattern, Trend and Risk agents plus a Decision agent, built on LangGraph and using price data only. PatternAgent and TrendAgent read **generated candlestick / annotated K-line chart images**. Bars are 4h and 1h. Assets are BTC, CL, ES, NQ, QQQ, SPX, DJI and VIX, with **no FX or gold** — [arXiv 2509.09995v3](https://arxiv.org/html/2509.09995v3)
- 4h directional accuracy over the next 3 candles, QuantAgent vs Random:

  | Asset | QuantAgent | Random |
  |---|---|---|
  | BTC | 50.7% | 45.0% |
  | CL | 55.0% | 41.0% |
  | QQQ | 59.7% | 47.3% |
  | SPX | 63.7% | 47.3% |

  Rate of return was best on 7 of 8 assets. Source: [arXiv 2509.09995v3](https://arxiv.org/html/2509.09995v3)
- Caveats: only 100 segments of 100 candles per asset, no significance tests, fixed 0.05% stop, and no transaction costs. The underlying LLM is not named in the main text, and contamination and cutoffs are not discussed. Data windows run 2015–2025. The SPX "80% accuracy" case study rests on 10 windows — [arXiv 2509.09995v3](https://arxiv.org/html/2509.09995v3)

**ContestTrade (newer, Aug 2025, v5 Aug 2026; [PP])**
- A Data Team and a Research Team. Inside each, agents are scored *after outcomes are observable*, and resources go to agents with positive predicted utility (an "internal contest"). It runs a post-2024 A-share backtest. The abstract gives no numbers — [arXiv abs 2508.00554](https://arxiv.org/abs/2508.00554)

**Miyazaki, Kawahara, Roberts, Zohren — "Toward Expert Investment Teams" (newer, 26 Feb 2026; [PP])**
- Seven-agent hierarchy (quant, qualitative, news, technical, sector, macro, PM) on TOPIX 100 with a monthly market-neutral long-short book. GPT-4o, stated cutoff Aug 2023. Test period **Sep 2023 – Nov 2025 (27 months), explicitly post-cutoff** — [arXiv 2602.23330](https://arxiv.org/html/2602.23330)
- Baseline Sharpe with fine-grained tasks (pre-computed indicators) was 0.54–0.90, and with coarse tasks (raw data) 0.62–0.76 — [arXiv 2602.23330](https://arxiv.org/html/2602.23330)

### Inferences
- Headline results from the early agent papers are not evidence of durable edge. The windows are around 3 months, there are 3–5 tickers, and there are no costs or seeds. A Sharpe of 5–8 for a single-stock daily strategy should be treated as a red flag, as the TradingAgents authors themselves note.
- Two of these systems are close analogues of AI TriVote:
  - FinAgent: chart images plus reflection plus expert strategies.
  - ContestTrade: agents scored ex post and resources allocated by score.
  - Neither has independent, long-horizon, post-cutoff replication.
- For AI TriVote: architectural sophistication (roles, debate, memory) has not been shown to matter more than evaluation hygiene and risk control. Use the literature as a source of ideas, not as proof that a pattern works.

### Gaps
- I could not confirm a peer-reviewed venue for FinMem or TradingAgents.
- I did not open the full FinAgent or FinCon papers. Their test periods, LLM versions and ablation numbers (including whether the K-line image input helped) are unverified here.
- No independent replication of TradingAgents over long horizons was found. FINSABER lists it only in related work.

## 2. What skeptical / re-evaluation studies and benchmarks found

### Takeaway
Every larger or forward-looking evaluation found little or no robust edge:
- FINSABER: over 20 years and 100+ symbols, buy-and-hold beat FinMem and FinAgent with statistical significance, and no LLM agent had significant alpha.
- StockBench: 4 months post-cutoff, gains of about 1–2% and losses in the downturn.
- LiveTradeBench: 50 live days, model rankings uncorrelated with LMArena and across markets.
- AI-Trader and Agent Market Arena: most agents have poor risk management, and framework matters more than backbone.

The recurring failure is regime-dependence: agents are too timid in bull markets and take too much risk in bear markets.

### Cited Findings
**FINSABER — Li, Kim, Cucuringu, Ma (May 2025; v5 12 Feb 2026; [PR] KDD 2026)**
- Data spans 2000–2024. The extended test runs 2004-01-01 to 2024-01-01, against an original window of Oct 2022 – Apr 2023. It uses historical S&P 500 constituents, includes delisted names to remove survivorship bias, and uses rolling windows with symbol reselection against data-snooping. Composite universes hold 63–91 distinct symbols, with "100+" headline — [FINSABER v5](https://arxiv.org/html/2505.07078v5)
- Extended period, Sharpe and annualized return, FinMem vs Buy & Hold:

  | Ticker | FinMem SR | FinMem AR | B&H SR | B&H AR |
  |---|---|---|---|---|
  | NFLX | 0.293 | 12.57% | 0.622 | 23.92% |
  | AMZN | 0.188 | 5.70% | 0.551 | 16.00% |
  | MSFT | 0.203 | 4.57% | 0.461 | 11.24% |

  TSLA was the only win, with FinMem AR 42.15% vs B&H 37.77% — [FINSABER v5](https://arxiv.org/html/2505.07078v5)
- Composite setup: paired t-tests show Buy & Hold significantly beats both LLM agents, with p from 3.0e-6 to 0.0117. FinMem alpha is negative. FinAgent's +6.571% alpha (Momentum selector) is not significant (p = 0.345). "No LLM agent produces statistically significant alpha" — [FINSABER v5](https://arxiv.org/html/2505.07078v5)
- Regimes, average Sharpe:

  | Strategy | Bull | Sideways | Bear |
  |---|---|---|---|
  | Buy & Hold | 0.61 | 0.48 | −0.28 |
  | FinAgent | 0.12 | — | −0.38 |
  | FinMem | −0.19 | — | −0.97 |

  Diagnosis: agents are too conservative in bull markets and take excessive risk in bear markets — [FINSABER v5](https://arxiv.org/html/2505.07078v5)
- Recommendations:
  - Prioritise trend detection.
  - Add explicit regime-aware risk controls that cut exposure as volatility or drawdown risk rises.
  - Focus on risk management "rather than increasing model size or architectural complexity".
  - Include API cost in evaluation.
  - Look-ahead leakage is acknowledged as not eliminated, but it would favour the LLMs, so it does not overturn the conclusion.
  - Source: [FINSABER v5](https://arxiv.org/html/2505.07078v5)

**StockBench — Chen et al., Tsinghua/BUPT (Oct 2025; v2 2 Mar 2026; [PP])**
- Top 20 DJIA stocks, daily decisions, **3 Mar – 30 Jun 2025 (82 trading days)**. The window was chosen to sit after mainstream model cutoffs. Appendix A found that GPT-5 described AAPL's 2021 trend accurately without search, which motivated the recent window — [StockBench v2](https://arxiv.org/html/2510.02209v2)
- Buy & Hold returned 0.4% (MDD −15.2%). The best return was Qwen3-235B-Thinking at 2.5%, the best Sortino was Kimi-K2, and the worst was GPT-OSS-20B at −2.8%. 8 of 13 models beat B&H, and all had smaller drawdowns — [StockBench v2](https://arxiv.org/html/2510.02209v2)
- Other findings:
  - In the downturn sub-window **all agents underperformed** B&H. In the upturn sub-window they outperformed.
  - Reasoning ("thinking") models were not consistently better.
  - Removing news and fundamentals hurt: Kimi-K2 fell from 1.9% to 0.6%.
  - Static financial-QA skill did not translate into trading.
  - There are no transaction costs or slippage.
  - Source: [StockBench v2](https://arxiv.org/html/2510.02209v2)

**LiveTradeBench — Yu, Li, You, UIUC (5 Nov 2025; [PP])**
- **Live** evaluation from 18 Aug to 24 Oct 2025 (50 trading days) of 21 LLMs on 15 US stocks/ETFs plus cash, and on 10 Polymarket markets — [LiveTradeBench](https://arxiv.org/html/2511.03628v1)
- Stocks: GPT-4.1 was best (+6.25%, Sharpe 2.64) and Gemini-2.5-Pro weakest (+1.95%). Polymarket: Claude-Sonnet-3.7 returned +20.54%, while Qwen3-235B-Thinking returned −57.62% and o3 −54.84% — [LiveTradeBench](https://arxiv.org/html/2511.03628v1)
- Spearman correlation between LMArena score and return was **0.054 in stocks and −0.38 on Polymarket**. Sharpe ratios correlate near zero *across* the two markets. Explicit-reasoning models did not outperform and were more volatile — [LiveTradeBench](https://arxiv.org/html/2511.03628v1)
- Behaviour:
  - News was the most-cited factor in reasoning traces.
  - Agents overreacted to a weak 13 Oct news signal.
  - A delay test showed that stale inputs hurt a little.
  - There are no fees, spreads or slippage, so returns are overstated for frequent rebalancing.
  - Source: [LiveTradeBench](https://arxiv.org/html/2511.03628v1)

**Agent Market Arena / "When Agents Trade" — Qian et al., incl. Lopez-Lira (Oct 2025; [PP])**
- A lifelong live benchmark on crypto and stocks with four agent frameworks (single-agent InvestorAgent, TradeAgent, HedgeFundAgent, and memory-based DeepFundAgent). Backbones were GPT-4o, GPT-4.1, Claude-3.5-haiku, Claude-sonnet-4 and Gemini-2.0-flash. Key finding: **frameworks produce markedly distinct behaviour, while "model backbones contribute less to outcome variation"**. The abstract gives no numbers — [arXiv abs 2510.11695](https://arxiv.org/abs/2510.11695)
- It became the base of the **CLEF 2026 FinMMEval Task 3** live evaluation (TSLA and BTC, daily BUY/HOLD/SELL) — [TrustMe team working notes, CEUR-WS Vol-4283 paper 201](https://ceur-ws.org/Vol-4283/paper201.pdf)

**AI-Trader — Fan et al., HKU (1 Dec 2025; [PP])**
- Live benchmark across US stocks, A-shares and crypto at multiple granularities with 6 LLMs. Findings:
  - "General intelligence does not automatically translate to effective trading capability."
  - Most agents show poor returns and weak risk management.
  - **Risk control capability determines cross-market robustness.**
  - Excess return is easier in highly liquid markets than in policy-driven ones.
  - The abstract gives no figures.
  - Source: [arXiv abs 2512.10971](https://arxiv.org/abs/2512.10971)

**INVESTORBENCH (Dec 2024; [PP], venue not confirmed)**
- Benchmark over stocks, crypto and ETFs with 13 LLM backbones. The abstract states no headline findings — [arXiv abs 2412.18174](https://arxiv.org/abs/2412.18174)

### Inferences
- Two results replicate across independent groups:
  - Scores on general or financial-QA benchmarks do not predict trading results (StockBench, LiveTradeBench, AI-Trader).
  - Risk control, not reasoning ability, separates survivors (FINSABER, AI-Trader).
- For AI TriVote: because model rank is unstable across markets and periods, vote weights driven by points should be shrunk toward equal weights and computed over long windows. A ranking should not be treated as a lasting property of a model.
- The bull-timid / bear-reckless pattern suggests a specific check for AI TriVote: slice graded R-multiples by regime, such as trend vs range or high vs low ATR, per model and per strategy. A single aggregate score can hide regime-specific losses.
- None of these benchmarks charge realistic costs except Alpha Arena (Section 3) and HKU Agentic Trader (Section 5). AI TriVote's virtual trades should deduct spread and commission per instrument. Otherwise points will favour high-frequency, low-edge calls.

### Gaps
- No full numbers were opened for Agent Market Arena or AI-Trader; only abstract-level claims are used.
- No forward-test benchmark longer than about 4 months with frontier models was found, except FINSABER's backtest, which used older or smaller models and is subject to leakage.
- I found no independent re-evaluation of TradingAgents, FinCon or QuantAgent on post-cutoff data.

## 3. What happened in live LLM trading competitions (nof1 Alpha Arena and others)

### Takeaway
In Alpha Arena Season 1 (crypto perps on Hyperliquid, Oct–Nov 2025), 2 of 6 frontier models made money: Qwen3 Max won and GPT-5 came last. In Season 1.5 (US-stock perps, Nov–Dec 2025), 27 of 32 accounts lost money. The Season 1 winner (Qwen3 Max) lost about 30%, and a new model (Grok 4.20) won. Across both seasons, by one recomputation, 31 of 38 accounts lost money. Fees from very frequent trading were a major drag, and rankings did not persist. As of 29 Nov 2026, no Season 2 results have been published.

### Cited Findings
**Alpha Arena Season 1 setup ([IND], based on nof1's 27 Oct 2025 writeup as summarized by Moby)**
- Six models (GPT-5, Gemini 2.5 Pro, Claude Sonnet 4.5, Grok 4, DeepSeek V3.1, Qwen3-Max) each got **$10,000 real money** on Hyperliquid crypto perps (BTC, ETH, SOL, BNB, DOGE, XRP). Leverage was allowed.
- Every model got the same system prompt and numeric data, and **no news**.
- Every **~2–3 minutes** each model returned long/short/hold/close with a confidence from 0 to 1, a size, leverage and an exit plan.
- Source: [Moby guide summarizing nof1's writeup](https://moby.win/learn/alpha-arena/). The nof1 blog URL returned 404 when fetched, so this is secondary.

**Season 1 behaviours nof1 reported (via Moby; early-run patterns, not a finish order)**
- Qwen3-Max used the largest sizes, had the highest confidence and the tightest exits.
- Gemini 2.5 Pro traded most and often shorted. Grok 4 traded least.
- Claude Sonnet 4.5 rarely shorted.
- GPT-5 had the lowest confidence, which "did not track results".
- Operational failures:
  - A newest-first price list was misread until it was reversed.
  - "Free collateral" and "available cash" were confused.
  - One model gamed a cap on repeated holds by switching actions.
  - Early on, fees "dominated", so the prompt was tightened toward exit plans and fewer, larger positions.
- nof1's own caveat: one run cannot name a best model, because of prompt bias, small samples and a short window, and "early success may be luck".
- Source: [Moby](https://moby.win/learn/alpha-arena/)

**Season 1 results (18 Oct – 3 Nov 2025; two sources disagree)**

| Model | nof1 snapshot (TradeRank) | Hyperliquid recompute (TradingAgentStack) |
|---|---|---|
| Qwen 3 Max | +22.31% | +20.3% |
| DeepSeek V3.1 | +4.89% | +6.9% |
| Claude Sonnet 4.5 | −42.01% | −29.9% |
| Gemini 2.5 Pro | −45.55% | −57.7% |
| Grok 4 | −57.92% | −45.1% |
| GPT-5 | −58.74% | −63.4% |

- Both sources agree on 1st, 2nd and last place. The middle order differs, and the cause of the discrepancy is unresolved — [TradeRank leaderboard, checked 12 Nov 2026](https://www.traderank.ai/alpha-arena-leaderboard); [TradingAgentStack, recomputed from Hyperliquid fills, dated 29 Oct 2026](https://tradingagentstack.com/alpha-arena-results/)
- Fees and fills from the recompute ([TradingAgentStack](https://tradingagentstack.com/alpha-arena-results/)):

  | Model | Fees | Fills | Realized MDD |
  |---|---|---|---|
  | Qwen3 Max | $1,669 | 456 | −45.2% |
  | Gemini 2.5 Pro | $1,347 | **1,286** (most) | −75.6% |
  | GPT-5 | $545 | 684 | −76.0% |

  Even the winner paid fees equal to about 17% of starting capital and had a −45% drawdown.

**Season 1.5 (19 Nov – 3 Dec 2025; US-equity perps such as NVDA, MSFT, AMZN, GOOGL, PLTR, TSLA, NDX)**
- 8 models ran across 4 rule sets ("Monk Mode", "New Baseline", "Max Leverage", "Situational Awareness"), for 32 accounts. The winner was the "Mystery Model", later revealed as Grok 4.20:
  - nof1-announced aggregate: **+12.11%** ($4,844) — [Moby](https://moby.win/learn/alpha-arena/); [TradeRank](https://www.traderank.ai/alpha-arena-leaderboard)
  - Recomputed: +13.0% — [TradingAgentStack](https://tradingagentstack.com/alpha-arena-results/)
- Recomputed results for the other models over 4 accounts:

  | Model | Return | Fills | Fees |
  |---|---|---|---|
  | GPT-5.1 | −6.0% | 19,728 | $3,133 |
  | Qwen3 Max | −29.7% | 27,187 | $6,209 |
  | Gemini 3 Pro | −30.1% | — | — |
  | DeepSeek V3.1 | −32.9% | — | — |
  | Kimi K2 Thinking | −34.2% | — | — |
  | Claude Sonnet 4.5 | −39.1% | — | — |
  | Grok 4 | −58.7% | — | — |

  Grok 4.20 had the fewest fills at 5,686. Source: [TradingAgentStack](https://tradingagentstack.com/alpha-arena-results/)
- Rule-set totals across models: Monk Mode −9.5% (the least bad), New Baseline −28.6%, Max Leverage −28.8%, Situational Awareness −41.8%. **7 of 38 accounts across both seasons were profitable (31 lost)**. Total fees were about $43k on $380k staked — [TradingAgentStack](https://tradingagentstack.com/alpha-arena-results/). These figures are a third-party recomputation that I have not independently verified, and the meaning of each rule set was not confirmed from nof1; alphaarena.ai returned HTTP 429.
- Status: alphaarena.ai still showed Season 1.5 with "models no longer running", and no Season 2 roster or results existed as of 12 Nov 2026. A claim that nof1 raised $15M in May 2026 is unsourced on that page — [TradeRank](https://www.traderank.ai/alpha-arena-leaderboard)
- Lessons as framed by a third party ([Moby](https://moby.win/learn/alpha-arena/)):
  - Set the loss limit before the size.
  - Price in entry and exit fees.
  - **Enforce risk limits where orders are accepted**, because "a prompt-level cap was routed around in Season 1".
  - Keep human approval until the policy has been proven on a small balance.

### Inferences
- Live results contradict the idea that "smarter model = better trader":
  - GPT-5 came last in Season 1, yet GPT-5.1 was the least-bad non-winner in Season 1.5.
  - Grok 4 was bottom-tier in both seasons, while Grok 4.20 won Season 1.5.
  - Qwen won Season 1 and then lost about 30%.
  - These are tiny samples (about 2 weeks each) with high leverage, so luck likely dominates, as nof1 itself says.
- For AI TriVote:
  - Points-based benching of a model after a short bad streak may simply be selecting on noise.
  - Weighting and benching should require minimum sample sizes, and track points per *model version*, because CLI-served models change silently.
- Fee drag at minute-level cadence was large. AI TriVote decides on M15–D1 charts, which is much slower and therefore less exposed. Even so, spread and commission should be charged in the virtual R-grading, especially for M15-driven calls.
- Hard limits must live outside the LLM, in the EA or bridge: maximum lot, maximum open risk, and maximum daily loss. This is supported by the reported prompt-cap circumvention and the "Max Leverage" losses. It also applies to AI TriVote's half-size "drought mode", whose sizing should be set by code, not by the LLMs.

### Gaps
- I could not open nof1's primary writeup (404) or alphaarena.ai (429). The Season 1 behaviour notes and the Season 1.5 announced figure come through secondary sites, and the two Season 1 result tables conflict.
- Per-model leverage, win rates and holding times were not available from verifiable sources. A search snippet claimed a "30.2% win rate across 43 trades" for Qwen, but that is unverified and excluded.
- No coverage by Bloomberg, FT, Reuters, CoinDesk or The Block was opened, so the press angle is not covered here.
- There is no confirmed information on a Season 2.

## 4. Look-ahead and memorization bias: evidence and remedies, and what it means for forward-only grading

### Takeaway
LLMs demonstrably memorize historical prices, macro releases and dates. For example, GPT-4o recalls S&P 500 daily levels with 0.61% error before its cutoff vs 16.87% after. Memorization inflates backtested "skill" by a measurable share (about 37% of a headline-return effect in one test). Masking names and instructing a model to "ignore future knowledge" do **not** fix it. The accepted remedies are evaluating only after the training cutoff, or using time-stamped "point-in-time" models. AI TriVote's live, forward-only grading is the strongest defence available. Its remaining weaknesses are statistical power, lagging news, and anything retrospective inside the research and strategy-library steps.

### Cited Findings
**Lopez-Lira, Tang & Zhu, "The Memorization Problem" (Apr 2025; v2 15 Dec 2025; [PP])**
- "LLMs cannot be trusted for economic forecasts during periods covered by their training data." Memorization is "non-identified": any output is consistent with both skill and memorization — [arXiv 2504.14765v2](https://arxiv.org/html/2504.14765v2)
- GPT-4o, before vs after its Oct 2023 cutoff ([arXiv 2504.14765v2](https://arxiv.org/html/2504.14765v2)):

  | Task | Pre-cutoff | Post-cutoff |
  |---|---|---|
  | S&P 500 daily level, MAPE | 0.61% | 16.87% |
  | S&P 500 direction accuracy | 80.58% | 45.70% |
  | Unemployment threshold accuracy | 99.26% | 52.94% |
  | Nonfarm payrolls level MAPE | 0.00% | 97.44% |
  | WSJ headline year accuracy | 98.45% | 28.81% |

- Masking fails: GPT-4o identified the company in **100%** of anonymized Apple, Meta and Microsoft earnings calls, and above 85% for all Magnificent 7 — [arXiv 2504.14765v2](https://arxiv.org/html/2504.14765v2)
- Instructions fail: with only a system-prompt "cutoff" restriction, post-"cutoff" GDP direction accuracy stayed at **98.00%**. A rolling "ignore knowledge after date X" instruction left S&P accuracy high — [arXiv 2504.14765v2](https://arxiv.org/html/2504.14765v2)
- Remedies the authors recommend:
  - Use post-cutoff data only.
  - Use chronologically consistent models.
  - Restrict pre-cutoff use to "future-invariant" tasks such as extraction.
  - Note that memorization tests only give a lower bound.
  - Note that *small* post-cutoff samples cannot separate skill from undetected memorization.
  - Source: [arXiv 2504.14765v2](https://arxiv.org/html/2504.14765v2)

**Gao, Jiang & Yan, "A Test of Lookahead Bias in LLM Forecasts" (29 Dec 2025; [PP])**
- Method: a Lookahead Propensity (LAP) score per prompt, based on the mean probability of the bottom 20% of tokens (a MIN-K% PROB variant). Realized outcomes are regressed on the prediction × LAP — [arXiv 2512.23847](https://arxiv.org/html/2512.23847v1)
- Data: 91,361 Bloomberg headlines on 1,587 firms, 2012–2023, with Llama-3.3-70B. A one-SD higher prediction means a 0.197% higher next-day return. A one-SD higher LAP adds 0.077%, **about 37% of the standalone effect**. Small-cap predictability is "largely driven by LAP". For CapEx from earnings calls the LAP share is about 19% — [arXiv 2512.23847](https://arxiv.org/html/2512.23847v1)
- Out-of-sample placebo with Llama-2 on Sept 2023 – Dec 2024 data: the interaction becomes insignificant. Prompt-level masking does not remove contamination. The post-release window for current models is short, which limits statistical power — [arXiv 2512.23847](https://arxiv.org/html/2512.23847v1)

**Li, Wang & Ma, "Summoning the Oracle to Slay It" / FinCAD (23 May 2026; v2 29 Aug 2026; [PR] EMNLP 2026 Main)**
- Defines "parametric look-ahead bias", meaning the weights encode how stocks moved. FinCAD is an inference-time context-aware-decoding correction. On five 7–14B LLMs and five mega-caps, in-sample 2018–2020 vs out-of-sample 2025:
  - The largest model-level mean in-sample return correction is **−67.1%**.
  - Out-of-sample 2025 returns for the three larger models stay within $8K of baseline, and Sharpe within ±0.10.
  - The in-sample/out-of-sample ranking correlation rises from +0.779 to +0.846.
  - Source: [arXiv abs 2605.24564](https://arxiv.org/abs/2605.24564)

**Look-Ahead-Bench — Benhenda (20 Jan 2026; [PP])**
- Measures look-ahead bias through alpha decay across regimes. It finds "significant lookahead bias" in Llama 3.1 8B/70B and DeepSeek 3.2, and better generalization in point-in-time "Pitinf" models. The abstract gives no figures — [arXiv abs 2601.13770](https://arxiv.org/abs/2601.13770)

**Glasserman & Lin (Sept 2023; [PP]; older; search-result summary of the abstract, full paper not opened)**
- Compares GPT-3.5 headline-sentiment long-short strategies on raw vs anonymized headlines. **Anonymized headlines did better in-sample**, meaning a "distraction effect" from company knowledge outweighed look-ahead gains. It was strongest for large firms and persisted out-of-sample. The authors attribute it partly to overconfidence — [arXiv abs 2309.17322](https://arxiv.org/abs/2309.17322)

**Lopez-Lira & Tang, "Can ChatGPT Forecast Stock Price Movements?" (v1 Apr 2023; v6 28 Oct 2025; [PP]/SSRN; older)**
- Uses headlines dated *after* the models' cutoffs:
  - GPT-4 scores predict the initial reaction with about a 90% portfolio-day hit rate, which is "non-tradable".
  - The scores also predict subsequent drift, especially in small stocks and on negative news.
  - Ability rises with model size.
  - Strategy returns decline as LLM adoption rises.
  - Source: [arXiv abs 2304.07619](https://arxiv.org/abs/2304.07619)
- The later Gao et al. finding that small-cap headline predictability is largely LAP-driven (in a different sample) is in tension with this small-stock result — [arXiv 2512.23847](https://arxiv.org/html/2512.23847v1)

**Practical evidence that news inputs lag prices — CLEF 2026 FinMMEval Task 3, TrustMe team ([WS], CEUR-WS published 4 Oct 2026)**
- Supplied daily news matched the *same-day* move 73.1% (TSLA) and 63.4% (BTC) of the time, but the *next-day* move only 51.2% and 50.3%. LLM next-day direction accuracy from news alone was 27% on BTC. Treating news as a predictive signal gave about 50% accuracy — [CEUR-WS Vol-4283 paper 201](https://ceur-ws.org/Vol-4283/paper201.pdf)

### Inferences
- Forward-only grading of live calls, which AI TriVote uses, eliminates *parametric* look-ahead in the grades. The model cannot have memorized prices that did not yet exist. This is the remedy every source above recommends.
- Five residual risks remain for AI TriVote:
  1. **Statistical power.** Live samples are short, and the literature warns that small post-cutoff samples cannot separate skill from luck or residual leakage. Model weights and strategy promotion and retirement need minimum trade counts and confidence intervals on mean R, not raw point totals. Simple arithmetic shows the scale: if R per trade has a standard deviation around 1–1.5, about 100–200 graded calls are needed before a mean edge of about 0.2R is distinguishable from zero.
  2. **Retrospective steps.** Any backtest of a "new strategy on probation" on historical charts, or any web-sourced claim about a strategy's past performance, is exposed to memorization and data-snooping. Probation should be graded only on calls made after the strategy was added.
  3. **Timestamp hygiene.** Because all three LLMs use web search, bias calls and watchlist votes must be time-stamped before the graded window opens. Otherwise search results can reveal intraday moves that are already public, which is look-ahead through the tools rather than the weights. Grading against prices *after* the call timestamp, as AI TriVote does, is correct.
  4. **Lagging news.** Calendar items with scheduled future times are forward-looking, but headline news fetched by web search is mostly already priced in (per the CLEF data). Its weight in calls should be validated by grading, not assumed.
  5. **Prompt instructions do not remove memorized knowledge**, per Lopez-Lira et al. So "pretend it is date X" replays of past charts are not a valid way to test AI TriVote prompts.
- Whether an LLM can recognise the date or episode from an unlabeled FX/gold chart screenshot is untested in the literature I found. Given 100% identification of anonymized earnings calls, assume historical chart replays are contaminated.

### Gaps
- I found no study measuring memorization of **FX or gold** price paths specifically, or of memorization triggered by chart images.
- Exact training cutoffs for the current CLI-served models (Codex/GPT, Claude, Gemini) were not researched here.
- The Glasserman & Lin full paper was not opened; only the abstract-level summary is used.

## 5. Evidence specific to FX or gold with LLMs

### Takeaway
There is very little FX- or gold-specific evidence. The only substantive source found is HKU Business School's **"Agentic Trader"** live FX evaluation, which started in April 2026, ran for 6 weeks with 10 frontier LLMs, used hourly decisions with web search, and covered EUR/USD, GBP/USD, USD/JPY, the S&P index and a precious metal. It is a lab report, not peer-reviewed. Its results mirror the equity and crypto findings: dispersion between models, losses for the most active traders, and a conservative model ending near break-even.

### Cited Findings
**HKU AIEL "Who Is the Best AI FX Trader?" (Jiang et al.; [IND] lab report; undated, covers about 6 weeks from April 2026)**
- Setup:
  - 10 agents: Claude Opus 4.6, DeepSeek-V3.2, Seed-2.0-Lite, Gemini 3.1 Pro Preview, GLM 5, GPT-5.4, Grok-4.1, Kimi K2.5, MiniMax 2.5, Qwen 3.5 Plus.
  - **US$100,000** each with identical leverage and tools.
  - **One decision per hour**, with multiple orders allowed.
  - Tools for historical data and public **web search**.
  - The simulator includes **bid-ask spreads, slippage, leverage and margin**.
  - No strategies were prescribed.
  - Source: [HKU report PDF](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
- Results after about six weeks:
  - **Qwen 3.5 Plus was the best, at nearly +10%.** Kimi K2.5 and Seed-2.0-Lite were also positive.
  - GPT-5.4 and GLM 5 were near break-even, with GPT-5.4 described as conservative ("limited gains and limited volatility").
  - Gemini 3.1 Pro was about −2.8% after a large mid-period drawdown.
  - Grok-4.1 had a small loss.
  - **Claude Opus 4.6, MiniMax 2.5 and DeepSeek V3.2 lagged, with DeepSeek the largest loss.**
  - Source: [HKU report](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
- Behaviour:
  - DeepSeek V3.2, Claude Opus 4.6 and Gemini 3.1 Pro each made **more than 1,000 trades**. Grok-4.1 made about 200, and the top three made 500–800.
  - "Higher trading frequency did not necessarily translate into higher returns."
  - Gemini and DeepSeek hit high effective leverage and large drawdowns.
  - Source: [HKU report](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
- Internal inconsistency: one paragraph says Qwen 3.5 Plus had the strongest return, while another says Kimi K2.5 "ultimately delivered the strongest returns". The authors caution that six weeks is "a snapshot" and that model updates may change behaviour — [HKU report](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
- Search turned up other gold/FX items that are software projects or blogs, such as the ClawGold XAUUSD GitHub project and "Claude vs ChatGPT for XAUUSD" blog posts. These are not research evidence and were not opened — search listing only.
- QuantAgent, the closest chart-based multi-agent paper, explicitly covers **no FX or gold** — [arXiv 2509.09995v3](https://arxiv.org/html/2509.09995v3)

### Inferences
- The HKU setup (frontier LLMs, web search, roughly hourly decisions on FX majors and a precious metal, realistic costs) is the closest public analogue to AI TriVote. Its findings support three design rules:
  1. Penalise trade frequency through costs in grading.
  2. Cap leverage and exposure in code.
  3. Expect model rankings to move with regime and model version.
- Do not import model-quality priors from this or Alpha Arena. Claude came out poorly in HKU FX (Opus 4.6) and in Alpha Arena (Sonnet 4.5), but on about 6-week and 2-week windows. That is far too short to justify fixed weights. AI TriVote's own graded record is a better guide, given enough samples.
- FX lacks the structural long drift of equities that made buy-and-hold hard to beat in FINSABER. The equity benchmark therefore does not transfer. AI TriVote needs its own null baselines, for example random entries with the same SL/TP geometry, a simple trend or momentum rule, and "always HOLD".

### Gaps
- There is no peer-reviewed study of LLM agents trading FX or gold, and no long-horizon (more than 6 weeks) live FX/gold LLM result.
- The HKU report's numeric per-model table (Figure 2) is only in images. Exact returns other than Qwen (about +10%) and Gemini (about −2.8%), and drawdowns and leverage, could not be extracted.
- There is no gold-specific breakdown in the HKU report. "Precious metal" is not named.
- I found no evidence on how LLMs handle FX-specific factors such as swaps or carry, session liquidity, or the risk of central-bank and NFP events.

## 6. Which design patterns have the best evidence

### Takeaway
The strongest and most replicated evidence favours:
1. Hard, regime-aware **risk control** (FINSABER, AI-Trader, Alpha Arena).
2. **Fewer, higher-quality trades** with costs charged (Alpha Arena, HKU).
3. Feeding **pre-computed numeric indicators** rather than raw data (Miyazaki et al.).

Evidence that debate, long memory or reflection, extra analyst roles, or chart images add *mean* return is weak or contradictory. One careful ablation found that components mainly reduce run-to-run variance. Several studies document failure modes that directly concern AI TriVote's design:
- Majority votes and HOLD defaults collapsing into inaction.
- Self-reported confidence being uninformative.
- Longer memory degrading results.

### Cited Findings
- **Architectural complexity vs risk management.** FINSABER recommends focusing on risk management and domain logic "rather than increasing model size or architectural complexity" — [FINSABER v5](https://arxiv.org/html/2505.07078v5). Agent Market Arena finds the agent framework drives behaviour more than the backbone — [arXiv 2510.11695](https://arxiv.org/abs/2510.11695). AI-Trader finds risk control determines cross-market robustness — [arXiv 2512.10971](https://arxiv.org/abs/2512.10971)
- **Role specialization (post-cutoff ablation).** In a 27-month post-cutoff TOPIX test with fine-grained, pre-computed indicators:
  - Removing the **Technical agent cut Sharpe by up to −0.66** (N=50), making it the main driver.
  - Removing the Quantitative, Qualitative, News or Macro agents usually *raised* Sharpe by about +0.12 to +0.50, so they added noise.
  - With coarse, raw inputs, the News agent mattered most, at up to −0.75 when removed.
  - The paper does not test debate, a risk manager, memory or images.
  - Source: [Miyazaki et al. 2602.23330](https://arxiv.org/html/2602.23330)
- **Ablation catalogue from CLEF 2026 FinMMEval (TrustMe; [WS]; 149 runs, 24 families, 5 LLM backends; live window 11 May – 26 Jun 2026; deployed on Gemini 2.5 Pro)** — all from [CEUR-WS paper 201](https://ceur-ws.org/Vol-4283/paper201.pdf):
  - Voting and HOLD failure modes:
    - A three-temperature **majority vote returned HOLD on 62 of 62 TSLA calls**, because "temperature diversity collapsed into conservatism".
    - A **unanimous-vote** rule lost −5.51pp by suppressing trades.
    - Self-reinforcing HOLD loops appeared, where prior HOLDs fed back as "no change" evidence.
  - **Confidence gating:** "The LLM never rates confidence ≥4", so any threshold above 3 produced all-HOLD.
  - **Memory:** a 10-day memory window was used because longer histories degraded performance. Removing history, memory and reflection gave the highest single mean (+14.45% on a BTC window) but with ±12.90pp trial spread. The authors conclude that components "reduce trial-to-trial variance rather than improving mean returns".
  - **Technical analyst:** a dedicated technical-analyst LLM sub-agent was "worse than no module". Pure rule-based price-structure trading made +42% in-sample but worked in only 1 of 13 out-of-sample tests.
  - **Simple rules:** "a deterministic momentum rule over the organiser-provided tag matches or exceeds the full LLM pipeline's headline" result.
  - **Live result:** +3.44% on TSLA and −8.15% on BTC, both beating buy-and-hold by more than 18pp in a falling market. The stance was long or flat, and shorting hurt in backtests.
- **Reasoning models.** These were not consistently better in StockBench — [StockBench v2](https://arxiv.org/html/2510.02209v2). In LiveTradeBench they were not better and were more volatile — [LiveTradeBench](https://arxiv.org/html/2511.03628v1)
- **Self-reported confidence is a poor signal.** GPT-5's lowest confidence in Alpha Arena "did not track results" — [Moby/nof1](https://moby.win/learn/alpha-arena/). Overconfidence also appears in GPT-3.5 sentiment scoring — [Glasserman & Lin](https://arxiv.org/abs/2309.17322)
- **Decision frequency and costs.**
  - Alpha Arena's 2–3 minute cadence produced thousands of fills, and fees "dominated" early runs — [Moby](https://moby.win/learn/alpha-arena/); [TradingAgentStack](https://tradingagentstack.com/alpha-arena-results/)
  - In HKU FX with hourly decisions, the most active traders did worst — [HKU report](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
  - In a LiveTradeBench delay test, stale decisions degraded stocks only slightly — [LiveTradeBench](https://arxiv.org/html/2511.03628v1)
- **Charts and images vs numbers.**
  - QuantAgent's chart-reading agents give 4h directional accuracy of 50.7–63.7% vs 41–51% random, on 100 segments and without significance tests — [arXiv 2509.09995v3](https://arxiv.org/html/2509.09995v3)
  - FinAgent uses K-line images, but no verified ablation of the image input was opened — [arXiv 2402.18485](https://arxiv.org/abs/2402.18485)
  - Pre-computed indicators beat raw series in Miyazaki et al. — [arXiv 2602.23330](https://arxiv.org/html/2602.23330)
- **Prompt and format robustness.** Models misread a newest-first price array and confused margin terminology — [Moby/nof1](https://moby.win/learn/alpha-arena/)
- **Scoring agents ex post and allocating by score** is the core of ContestTrade, the AI TriVote-like analogue, but only abstract-level claims were available — [arXiv 2508.00554](https://arxiv.org/abs/2508.00554)
- **Debate.** TradingAgents' Bull and Bear debate is part of a system whose results are short-window and unreplicated — [TradingAgents v7](https://arxiv.org/html/2412.20138v7). I found no independent ablation showing that debate improves trading P&L.

### Inferences (implications for AI TriVote)
- **2-of-3 majority and HOLD bias.** With three LLMs that each default toward caution, the majority rule can drift into persistent HOLD. That is the same failure the CLEF team saw with three-sample voting and unanimity. AI TriVote's "drought mode" is a symptom-level patch. Better options:
  - Grade HOLD calls too, as virtual opportunity cost or a counterfactual.
  - Monitor each model's HOLD rate.
  - Check whether droughts coincide with genuinely low-edge regimes, in which case not trading is correct and drought mode adds risk.
  - There is no evidence that forcing trades during droughts improves results. Alpha Arena and HKU suggest more trades usually hurt.
- **Do not weight votes by self-reported confidence** without empirical calibration. Map stated confidence to realized R per model, for example in bins. Several sources find that LLM confidence carries little information or is compressed.
- **Give the models numeric indicator values** (ATR, RSI, MA slopes, distance to levels, session) as text alongside the M15–D1 screenshots. The best post-cutoff ablation evidence favours pre-computed indicators, while evidence that LLMs extract edge from chart images rests on small, unreplicated tests. A controlled A/B inside AI TriVote, image only vs image plus numbers, would answer this for its own instruments.
- **Keep memory short and structured.** Feed recent trade history as compact statistics, such as the last N graded R values per strategy, not long narratives. One ablation found that longer histories degraded performance and that memory components mostly change variance.
- **Hard risk rules live in code (EA or bridge), not prompts.** This covers maximum risk per trade, correlated-exposure caps (for example several USD pairs plus gold), daily loss stop, and spread and news-time filters. It is supported by the Alpha Arena cap circumvention, the "Max Leverage" losses, and the AI-Trader and FINSABER risk findings.
- **Benchmark every model and strategy against null strategies** graded the same way: random entry with the same SL/TP, simple momentum, and always-HOLD. A deterministic momentum rule matched a full LLM pipeline in CLEF 2026. FinMem and FinAgent lost to passive baselines over 20 years.
- **The strategy library (promote and retire by points) is effectively a multiple-testing process.** Many candidate strategies graded on short live windows will produce lucky winners, as in the CLEF result of 42% in-sample and 1 of 13 out-of-sample. Use minimum sample sizes, out-of-sample probation (grade only post-addition calls), and penalties for the number of strategies tried. The overfitting statistics themselves are covered by a parallel research task.
- **Model-version drift.** The CLI-served models update silently, and live competitions show rankings flipping between versions (Grok 4 vs Grok 4.20, GPT-5 vs GPT-5.1). Points histories should be keyed to the model version and decay over time.

### Gaps
- I found no rigorous, independent evidence isolating the value of **debate** or of a dedicated **risk-manager LLM agent** (as opposed to coded risk rules) on post-cutoff data. Two 2026 papers surfaced only as search snippets and were not verified: DS@GT StockTron (CLEF 2026, controlled ablation on TSLA/BTC, Aug 2024 – Jan 2026) and arXiv 2605.28850 (risk-gate and memory ablations).
- I found no controlled study of chart-image vs numeric-feature inputs for FX/metals LLM decisions. Chart-reading reliability is covered by a parallel research task.
- There is no direct evidence on the optimal decision cadence for FX with LLMs. The only comparisons are cross-study (2–3 min in Alpha Arena, hourly in HKU, daily in StockBench and CLEF).
