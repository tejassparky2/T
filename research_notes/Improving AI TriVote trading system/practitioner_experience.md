# Practitioner experience with LLM-driven trading bots and multi-LLM trading systems (Reddit, HN, GitHub, blogs; as of 2026-11-29)

Source-access note: Reddit could not be read. WebFetch refused old.reddit.com, and WebSearch refused the reddit.com domain ("not accessible to our user agent"). Reddit content below therefore comes only from press coverage that I opened, and it is labelled that way. Three other pages were blocked (HTTP 403): Interactive Brokers Campus/Robot Wealth, aiweekly.co (which summarises an r/AI_Agents 90-day benchmark), and Forex Peace Army. nof1.ai blog URLs returned 404. HN threads were read as JSON through hn.algolia.com/api/v1/items/<id>. GitHub issues were read through the GitHub REST search API, which returns issue bodies. The repository endpoints themselves were blocked, so star counts for the large repos are unverified.

## 1. Reddit and the retail community: what LLM-for-trading experimenters report, and the common pitfalls

### Takeaway
Viral posts that grew out of Reddit report short, self-reported windows dominated by one or two winners, with a human executing the trades. Every structured public test I could open (Alpha Arena, HKU Agentic Trader, the TradingAgents permutation proposal) concludes the results are too short or noisy to show skill. The practitioner consensus I could reach outside Reddit is "no persistent edge yet; LLM as assistant, not decision-maker". I could not verify the Reddit community's own consensus directly.

### Cited Findings
- **The "$100 ChatGPT micro-cap portfolio" (anecdote, n = 1 portfolio, 4 weeks).** Nathan Smith, a high-school student, shared it via r/dataisbeautiful plus GitHub and Substack. ChatGPT chose weekly U.S. micro-caps under $300M, set sizing and stops, and Smith executed the trades by hand. Reported: +23.8% in the first 4 weeks against Russell 2000 +3.9% and XBI +3.5%, Sharpe 0.94. One stock (CADL) produced about half the profit. Smith stepped in "only when ChatGPT contradicts itself". Decrypt noted that one month is too short to assess. The planned run was June 27 to Dec 27, 2025. — [Decrypt, 2025-07-31](https://decrypt.co/332826/high-school-students-chatgpt-trading-bot)
- **Practitioner-blog consensus (Apr 2026).** "So far, the results are indistinguishable from random". Tracked projects (Alpha Arena, Prediction Arena, Rallies, Traderank, the ChatGPT micro-cap portfolio) show no persistent out-of-sample edge. Also: "When LLM agent trading strategies start working, you will not hear about it for a while." This is an opinion piece with no numbers and a promotional event plug. — [Magis Substack (A. Izydorczyk), 2026-04-13](https://magis.substack.com/p/ai-trading-bots-dont-work-yet)
- **LLM-generated strategies: forward tests diverge from backtests (anecdote, 5 strategies).** All five LLM-designed prop-firm strategies (Claude, Grok3, Manus, two OpenAI models) "backtested well". Only three were profitable in simulated forward testing, and the author says profitability "strongly correlates with risk management implementations". Most strategies tracked the daily loss limit but not the trailing max-loss limit. Paywalled, no figures visible. — [ATS Research Substack, 2025-05-25](https://automatedtradingstrategies.substack.com/p/using-ai-to-pass-funded-trader-evaluations-48d)
- **Overfitting by "improve this" prompting (anecdote).** Asking an LLM to "improve" a strategy usually adds filters and gives an overfit system. Gemini's first version had a 73% win rate but only 49 trades in 18 years, with average win/loss 0.43. A Claude Opus 4 review raised profit factor from 1.85 to 2.31 before any optimisation. The author admits that walk-forward, Monte Carlo and variance tests were not done. — [The Rogue Quant Substack, 2025-07-23](https://roguequant.substack.com/p/can-llms-really-build-robust-trading)
- **"AI for formatting, rules for trading" (anecdote, gold).** A version where the LLM made the trade calls had profit factor 0.72. The author replaced it with deterministic rules, which backtested at +99.4% over about 2 years (99 trades, max DD 17.5%). Buy-and-hold gold returned +142% over the same period. 7 free-tier models were tried and only 1 ran reliably. Not live. — [DEV Community (A. Al allaqi), 2026-04-21](https://dev.to/alallaqi/i-built-a-gold-trading-bot-from-scratch-heres-what-actually-works-and-what-destroyed-my-account-3pij)
- **Chart-image LLM bot, paper only (anecdote).** Gemini Flash reads a rendered candlestick chart every 4H. The image is downscaled from 4K to 1080p to cut visual-token cost by about 75%. The model must state a falsification condition, and deterministic gates sit before execution (ADX trend cross-check, quality score, six risk guards). EV and Kelly sizing are computed in code, and reasoning is separated from execution because "an API timeout during a critical exit" could cost money. The bot over-learned from noise-driven wins, so a "surprise ratio" was added to memory. No performance metrics are published. — [DEV Community (qrak), Jul 2026](https://dev.to/qrak/llm-trader-bot-3625)

### Inferences
- The same failure modes recur across retail reports: tiny samples, a single regime (a tech or gold bull run), no random or buy-and-hold control, a human in the loop who quietly fixes contradictions, and self-reported numbers.
- Builders who kept going moved the LLM out of the final trade decision and behind deterministic gates, or into roles like formatting and pattern reading.

### Gaps
- I could not read r/algotrading, r/Forex, r/Daytrading, r/LocalLLaMA, r/ChatGPT, r/ClaudeAI, r/OpenAI or r/quant directly, so there are no thread-level quotes, scores or dates from Reddit.
- I could not confirm the final 6-month result of the $100 micro-cap experiment. A search snippet (Switzer, not opened) said it ended early after 10 weeks at +32%. Unverified.
- I could not open the r/AI_Agents "90-day benchmark: expensive LLMs underperform cheaper models" summary (aiweekly.co returned 403).

## 2. Hacker News: critiques of Alpha Arena, TradingAgents, "LLMs trade stocks" experiments

### Takeaway
HN commenters return to the same critiques every time: you cannot meaningfully backtest an LLM (contamination from its training data), one run per model is not evidence, results need random and index controls, fees and frictions decide outcomes, and token costs swamp any edge. The most useful practitioner advice in the TradingAgents thread: deterministic code decides what is allowed, and the LLM only ranks pre-validated candidates. One commenter dismissed rounds of LLMs agreeing with each other as "hallucination and self approval city".

### Cited Findings
- **TradingAgents thread (HN, 2026-09-08, 120 points, 81 comments):**
  - i_eat_rocks runs a day-trading bot. They say deterministic code should decide what may be traded, with the LLM only ranking pre-validated candidates, and warn that a "round robin of LLMs is just hallucination and self approval city". They also stress removing look-ahead leakage and say data quality matters more than agent design.
  - hacker_9, citing a decade in hedge funds, says agents sharing "the same brain" gain nothing from specialisation, and that Reddit sentiment and TA are lagging indicators.
  - jatins asks whether backtests are contaminated ("wouldn't the model weights already have the data?").
  - BenoitP says the design "helps you spend more token". The project author linked a live blog showing small losses so far. — [HN 49605822](https://news.ycombinator.com/item?id=49605822)
- **"We gave 5 LLMs $100K to trade stocks for 8 months" (HN, 2025-12-04).** This was a backtest run only after each model's training cutoff, with date-limited tools. Grok was cited at about +56%. The author said the results were not statistically significant.
  - Critiques: mlmonkey, "You cannot backtest LLMs. You can only 'live' test them going forward". Nevermark, "Just one run per model? That isn't backtesting". driverdan noted VTI was up 10%+ over the window. Others pointed out there was no market impact or random control. — [HN 46154491](https://news.ycombinator.com/item?id=46154491)
  - In the same thread, dash2 called nof1's Alpha Arena results "underwhelming", and mjk3026 could not reconcile the nof1 results with the backtest results. — [HN 46154491](https://news.ycombinator.com/item?id=46154491)
- **"Show HN: Watch 3 AIs compete in real-time stock trading" (HN, 2024-12-31, 270 points, 204 comments).** GPT-4o, Gemini 1.5 Pro and Claude 3 Sonnet each pick one stock per day with $5 per trade.
  - aredox: "They should have added a pure random bot as a control".
  - The author admitted "the prompt that I am using does bias towards buying".
  - mind-blight asked whether the same input gives the same trades, or whether reordering changes them. Left unanswered.
  - vasco predicted "a slow crawl down into zero eaten up by fees" and said the best decision most days is not to trade.
  - One pick's reasoning cited a "Phase 3" trial that appears to be hallucinated. — [HN 42559744](https://news.ycombinator.com/item?id=42559744)
- **"I spent a year and $5,700 to see if ChatGPT can beat the market" (HN, 2024-05-27, 39 points, 42 comments).** 19 real-money experiments at CAD 300 each returned +11.54% against SPY +8.89%. A single NVDA position drove most of the outperformance. Commenters called it cherry-picked, "fooled by randomness over very short intervals", disputed the benchmark figure and asked for drawdowns. — [HN 40493026](https://news.ycombinator.com/item?id=40493026)
- **Alpha Arena got almost no HN discussion.** The submissions scored 1–2 points with 0 comments (2025-10-18, 2025-10-23, and 2025-12-07 for "Grok 4.20 tops alpha arena"). — [HN search, 'alpha arena nof1'](https://hn.algolia.com/api/v1/search?query=alpha%20arena%20nof1&tags=story)
- **Alpha Arena Season 1 (Oct 18 to Nov 3, 2025; $10,000 per model).** Final balances as reported by ForkLog:

  | Model | Final balance | Return |
  |---|---|---|
  | Qwen3 Max | $12,231 | +22.3% |
  | DeepSeek | $10,489 | +4.9% |
  | Claude Sonnet 4.5 | $5,799 | −42.0% |
  | Gemini 2.5 Pro | $5,445 | −45.6% |
  | Grok | $4,208 | −57.9% |
  | GPT-5 | $4,126 | −58.7% |

  Founder Jay A. Zhang: "LLMs do not handle numerical time series data well, but that was the entire context we provided them." Other secondary sites give different per-model figures, and I could not open nof1's own pages (404). — [ForkLog, 2025-11-04](https://forklog.com/en/four-out-of-six-ai-models-suffer-losses-in-trading-tournament/)

### Inferences
- A system like AI TriVote, which grades calls live and forward, avoids the "you cannot backtest an LLM" objection for its vote records. Any backtest of the strategy library, or of research outputs, still inherits that objection.
- The "self approval" critique applies most when the voters share inputs and similar training data. A 2-of-3 vote reduces idiosyncratic errors, but it does not remove shared biases, such as the long and buy bias several HN posters observed in prompts.

### Gaps
- No HN thread with substantive discussion of Alpha Arena itself was found. Its Season 1.5 and Season 2 results come only from 2-point HN submissions and news sites.

## 3. GitHub projects and issue trackers: real-world performance, bugs, cost per decision, reliability, design patterns

### Takeaway
The big open-source frameworks (TradingAgents, ai-hedge-fund) present themselves as research or educational tools and publish no live track record. Their issue trackers are the best practitioner evidence available, and they show five recurring problems: silent look-ahead leaks, nondeterministic ratings on identical inputs, structured output that falls back to free text, rate-limit (429) aborts, and silent degradation where a run "succeeds" with missing data. The few MT5 + multi-LLM repos are tiny and demo-only.

### Cited Findings
**Nondeterminism**
- A TradingAgents user running the same code, model, ticker and date on two instances (and repeatedly on one instance) "often see[s] different results (ratings)… with a flip of a coin". — [TradingAgents #1239, 2026-08-17](https://github.com/TauricResearch/TradingAgents/issues/1239)

**Statistical significance**
- A proposal to add a within-date rating-shuffle permutation test: "With the grid sizes people can afford (a few tickers × weekly dates, so tens of cells), a 60% hit rate or a +1% mean alpha is often inside the noise". On synthetic no-skill grids it gave p < 0.05 in 3% of 200 runs. — [TradingAgents #1630, 2026-10-31](https://github.com/TauricResearch/TradingAgents/issues/1630)

**Structured output**
- On DeepSeek thinking models, the structured call fell back to free text 11 times across 10 runs (about 21 LLM calls per run), visible only as a logger warning. Ratings were rescued by regexes on `**Rating**:` labels, but "numeric schema fields (entry price, stop loss) have no such safety net". — [TradingAgents #1390, 2026-09-23](https://github.com/TauricResearch/TradingAgents/issues/1390)

**Silent degradation**
- With the `chatgpt` provider (ChatGPT Pro sign-in), parallel tool calls reached the tools with empty arguments. Analysts then wrote reports without data, yet the run still printed "Analysis Complete!", so nothing told the user the analysis was done blind. — [TradingAgents #1672, 2026-11-09](https://github.com/TauricResearch/TradingAgents/issues/1672)

**Cost and caching**
- One pipeline run makes 16–22 LLM calls with about 0% prompt-cache hits, because dates and tickers are injected into system prompts and history is wiped between stages. The issue author estimates "~30-40% unnecessary overhead". — [TradingAgents #750, 2026-05-06](https://github.com/TauricResearch/TradingAgents/issues/750)

**Look-ahead bugs found in practice**
- **News after the close (TradingAgents #1518).** News published after the US close but before 00:00 UTC on day d leaked into decisions for day d, which are scored from close(d). That is exactly where earnings releases land. — [TradingAgents #1518, 2026-10-13](https://github.com/TauricResearch/TradingAgents/issues/1518)
- **Other leaks, by issue title only.** Future news via yfinance ([#1007, 2026-06-08](https://github.com/TauricResearch/TradingAgents/issues/1007)), revised FRED macro data ([#1275, 2026-08-30](https://github.com/TauricResearch/TradingAgents/issues/1275)), current Reddit and StockTwits sentiment in historical runs ([#1220, 2026-08-09](https://github.com/TauricResearch/TradingAgents/issues/1220)), and fundamentals stamped with wall-clock now() ([#1300, 2026-09-04](https://github.com/TauricResearch/TradingAgents/issues/1300)).
- **Model-weight leakage.** Even with date-filtered inputs, "a 2026-trained LLM… backtesting decisions in 2023" may already encode the outcomes. — [TradingAgents #805, 2026-05-11, open](https://github.com/TauricResearch/TradingAgents/issues/805)

**Rate limits**
- Multi-agent runs abort on transient 429s because the retry budget is not configurable (title). — [TradingAgents #1091, 2026-06-25](https://github.com/TauricResearch/TradingAgents/issues/1091)
- A Yahoo rate limit "reads as a delisted symbol" (title). — [TradingAgents #1386, 2026-09-23](https://github.com/TauricResearch/TradingAgents/issues/1386)
- ai-hedge-fund has several data-API throttling issues (titles). — [#295](https://github.com/virattt/ai-hedge-fund/issues/295), [#333](https://github.com/virattt/ai-hedge-fund/issues/333), [#346](https://github.com/virattt/ai-hedge-fund/issues/346) (May–Jun 2025)

**Subscription auth inside frameworks**
- A request to add a Codex provider using the "locally installed, ChatGPT-authenticated Codex runtime", explicitly "without extracting, forwarding, or translating its tokens". — [TradingAgents #1231, 2026-08-14](https://github.com/TauricResearch/TradingAgents/issues/1231)

**Framework self-descriptions**
- ai-hedge-fund is "for educational and research purposes only… Not intended for real trading", and its paper mode uses fake money. — [ai-hedge-fund README](https://raw.githubusercontent.com/virattt/ai-hedge-fund/main/README.md)
- The TradingAgents paper abstract claims "notable improvements in cumulative returns, Sharpe ratio, and maximum drawdown" without numbers. Versions run from Dec 2024 to Jun 2025. — [arXiv 2412.20138](https://arxiv.org/abs/2412.20138)

**Closest architectural analogue to AI TriVote**
- What it does: GPT and Claude via CLI, Gemini via CLI, and DeepSeek via API vote independently. Votes are weighted `action_value * confidence` (default weight 0.25 each) with thresholds of ±0.50 for full size and ±0.35 for reduced size, plus 3/4 agreement on market regime. An executor agent can EXECUTE, REJECT or MODIFY. It runs on an M15 loop, uses the Windows MetaTrader5 Python package, and trades a demo account only.
- Risk limits: 1% risk per trade, 3% daily loss, 10 trades per day, 5 concurrent positions, 50% drawdown "HARD STOP".
- Known issue: "CLI agents… may hit encoding issues or session timeouts on long runs", with the DeepSeek API path the most reliable. No results are published. 5 stars, pushed 2026-11-03.
— [Caesarcph/multi-agent-quant](https://github.com/Caesarcph/multi-agent-quant)

**Other MT5+LLM repos (all small)**
- tradememory-protocol, a decision audit trail and memory layer for AI trading agents: about 1,453 stars.
- mt5-trade-split-manager, a Claude-friendly MT5 EA: about 93 stars.
- Several MT5 MCP servers with fewer than 10 stars.
- None publishes verified live performance. — [GitHub repo search, retrieved 2026-11-29](https://api.github.com/search/repositories?q=mt5+llm+OR+metatrader+gpt+OR+metatrader+gemini+OR+mt5+claude&sort=stars)

### Inferences
- What practitioners report most often is not that the model is dumb but that the pipeline silently changed what the model saw or returned: leaks, dropped tool arguments, schema fallbacks, model swaps. AI TriVote needs per-call evidence logs (the inputs actually sent, the model actually used, whether the schema was valid) to trust its own grading.
- Nondeterminism (#1239) means a single sample per AI per bar is a noisy estimate of that AI's view. Benching or weighting from short histories will partly reward luck. #1630 gives a cheap way to test whether votes beat chance without extra LLM calls: shuffle votes within the same bar across symbols.

### Gaps
- No repo or issue publishes a dollar cost per decision for subscription CLIs. TradingAgents only counts calls per run (16–22).
- I could not verify the star counts for TradingAgents, ai-hedge-fund or FinRL/FinGPT/FinRobot (repo endpoints were blocked), and I did not review FinRL, FinGPT or FinRobot issues.

## 4. Engineering lessons for this architecture: subscription CLIs headless, usage limits and ToS, structured output, latency, MT5 under Wine, monitoring and kill-switches

### Takeaway
All three vendors document headless CLI use. Anthropic explicitly says `claude -p` on a subscription draws from subscription limits. Still, each vendor frames subscription limits around ordinary individual use, and recommends API keys for automation (OpenAI) or developer products (Anthropic). They reserve the right to enforce without notice, and the billing rules for automated use changed or nearly changed in 2026. The CLI issue trackers show multi-minute hangs, capacity 429s, quota burn complaints and silent model fallback (Gemini). A design that polls every M15 bar needs hard timeouts, an abstain-on-failure rule, model-identity logging and a non-subscription fallback.

### Cited Findings
**Anthropic / Claude Code**
- **Consumer Terms (effective 2025-10-08)** prohibit accessing the Services "through automated or non-human means, whether through a bot, script, or otherwise", "except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it". — [Anthropic Consumer Terms](https://www.anthropic.com/legal/consumer-terms)
- **Claude Code legal page:**
  - "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK."
  - OAuth is "designed to support ordinary use of Claude Code and other native Anthropic applications."
  - "Anthropic reserves the right to take measures to enforce these restrictions and may do so without prior notice."
  - Signing in to the unmodified Claude Code binary with your own subscription is not prohibited.
  — [Claude Code: Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- **Agent SDK billing:**
  - Anthropic announced (May 2026) that Agent SDK and `claude -p` usage would move to a separate credit pool.
  - June 15, 2026: "We've paused the previously-announced changes… Claude Agent SDK, `claude -p`, and third-party app usage still draw from your subscription limits."
  - Oct 7, 2026: Max, Ultra and Team plans include monthly API credits, usable by `claude -p` with a linked Console API key.
  — [Claude Help Center 15036540](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-plan)
- **Headless docs:**
  - **Structured output.** `--output-format json` plus `--json-schema` puts the result in `structured_output`, but "if a run ends without valid structured output… the response has no `structured_output` field". The JSON output includes a client-side `total_cost_usd` estimate. `--max-budget-usd` exists. SIGTERM exits with code 143 and records no result.
  - **Retry events.** `system/api_retry` events report categories such as `rate_limit` and `overloaded`.
  - **Bare mode.** `--bare` "never reads OAuth credentials" and "will become the default for `-p` in a future release".
  - **Project config without trust.** Without `--bare`, `-p` runs the project's hooks and `.mcp.json` servers "even in a folder you've never trusted".
  — [Claude Code: Run programmatically](https://code.claude.com/docs/en/headless)
- **Field reports (Claude Code issues):**
  - "Instantly hitting usage limits with Max subscription": 1,502 comments, open. — [anthropics/claude-code #16157, 2026-01-03](https://github.com/anthropics/claude-code/issues/16157)
  - "Max plan session limits exhausted abnormally fast since March 23, 2026": 879 comments, open. — [#38335](https://github.com/anthropics/claude-code/issues/38335)
  - "hanging / freezing / stuck… for 5-20minutes or more": 135 comments. — [#26224, 2026-02-17](https://github.com/anthropics/claude-code/issues/26224)
  - A request for programmatic quota visibility, still open. — [#13585, 2025-12-10](https://github.com/anthropics/claude-code/issues/13585)

**OpenAI / Codex CLI**
- **`codex exec`.** Supports `--json` (JSONL events), `-o`, and `--output-schema` for "a final response that conforms to a JSON Schema". The default sandbox is read-only.
- **Auth for automation.** "API keys are the right default for automation". ChatGPT-managed auth is an advanced path for trusted runners or for users who need ChatGPT/Codex rate limits. "Treat `~/.codex/auth.json` like a password."
— [Codex non-interactive mode docs](https://learn.chatgpt.com/docs/non-interactive-mode)
- **Plan limits.** Codex limits "vary by plan" and run in "5-hour and weekly Codex usage windows". "OpenAI Support does not reset ChatGPT or Codex usage limits". GPT-5.4 and GPT-5.4 mini were withdrawn from Codex on Aug 31, 2026 (model churn). — [OpenAI Help: Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540)
- **ChatGPT Terms of Use (effective 2026-01-01)** prohibit "Automatically or programmatically extract data or Output" and circumventing rate limits. — [OpenAI Terms of Use](https://openai.com/policies/terms-of-use/)
- **Field reports.** "Codex CLI hangs indefinitely on all prompts": 131 comments, 2026-03-09. "stream disconnected before completion": 2026-01-26. — [openai/codex #14048](https://github.com/openai/codex/issues/14048), [#9872](https://github.com/openai/codex/issues/9872)

**Google / Gemini CLI**
- **Terms.** Terms depend on the auth method. Using third-party software to reach "the services powering Gemini CLI" via its OAuth "is a violation… may be grounds for suspension or termination". The official CLI itself is fine. — [Gemini CLI ToS & privacy](https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/resources/tos-privacy.md)
- **Quotas.** Requests per user per day: 1,000 (Code Assist individual), 1,500 (Google AI Pro), 2,000 (AI Ultra). There are per-minute limits but the page gives no figure. "Model requests will be made across the Gemini model family as determined by Gemini CLI." — [Gemini CLI quotas](https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/resources/quota-and-pricing.md)
- **Headless output.** JSON output has a fixed shape (`response`, `stats` including per-model tokens and latency, `error`). Exit codes are 0, 1, 42 and 53 (53 = turn limit). There is no user-supplied schema. — [Gemini CLI headless docs](https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/cli/headless.md)
- **Field reports (Gemini CLI issues):**
  - With the model pinned to gemini-3.1-pro-preview, the CLI "silently fell back to a lesser model (Flash)" on a `MODEL_CAPACITY_EXHAUSTED` 429. — [#24039, 2026-03-27](https://github.com/google-gemini/gemini-cli/issues/24039)
  - Frequent 429 "No capacity available for model gemini-3.1-pro-preview" on a trivial `gemini -p`. — [#25179, 2026-04-11](https://github.com/google-gemini/gemini-cli/issues/25179)
  - "--model pin silently leaks" to hardcoded auxiliary models (title). — [#26938](https://github.com/google-gemini/gemini-cli/issues/26938)
  - QUOTA_EXHAUSTED did not trigger fallback in headless `-p` for OAuth users (title). — [#26840](https://github.com/google-gemini/gemini-cli/issues/26840)
  - Headless `-p` with piped stdin hangs at 100% CPU when the input contains `"@scope/pkg"` (title). — [#29434, 2026-09-21](https://github.com/google-gemini/gemini-cli/issues/29434)
  - Hangs in non-interactive mode. — [#16567](https://github.com/google-gemini/gemini-cli/issues/16567)
  - Orphaned processes at 100% CPU. — [#15874](https://github.com/google-gemini/gemini-cli/issues/15874)
  - "Increased number of 503 errors": 70 comments. — [#7227](https://github.com/google-gemini/gemini-cli/issues/7227)

**Latency against bar timing (vendor anecdote)**
- In a multi-pair forward test, "Opus 4.7 occasionally arrives at a decision after the favorable entry window has closed" and "GPT-5.5 is sometimes too fast in pre-news quiet periods". — [MQL5 blog (D. Arribas Lopez), 2026-05-12](https://www.mql5.com/en/blogs/post/769241)

**MT5 under Wine (anecdote, 2023)**
- An EA calling a .NET DLL crashed MT5 "every second EA launch" under wine-8.0.1. The cause was .NET Framework not properly installed in the Wine prefix. — [MQL5 forum "MetaTrader 5 on Linux" p.24, 2023-07-28/31](https://www.mql5.com/en/forum/10114/page24)
- The analogous multi-LLM repo avoids Wine and runs on Windows because the MetaTrader5 Python library requires it. — [Caesarcph/multi-agent-quant](https://github.com/Caesarcph/multi-agent-quant)

**Monitoring and kill-switch patterns seen in the wild**
- Hard daily and account limits enforced outside the LLM: a 3% daily loss limit, a 10-trades/day cap and a 50% drawdown HARD STOP. — [Caesarcph/multi-agent-quant](https://github.com/Caesarcph/multi-agent-quant)
- Deterministic gates, a separate executor, and a dead-letter queue for failed order forwards. — [qrak, DEV](https://dev.to/qrak/llm-trader-bot-3625)
- "Deterministic code should decide what's legal to trade". — [HN 49605822](https://news.ycombinator.com/item?id=49605822)

### Inferences
- **ToS risk.** Calling the official, unmodified CLIs with the owner's own logins sits inside what Anthropic and Google explicitly allow. The clearest risk is Anthropic's "ordinary, individual usage" framing, together with the Consumer Terms' general ban on bot access that does not go through an API key. A 24/5 job hitting `claude -p` every 15 minutes per symbol is arguably not "ordinary individual" use. OpenAI's ToU clause on "programmatically extract… Output" sits awkwardly with its own documented `codex exec` plus ChatGPT-auth path. Treat all three as gray-to-acceptable, but subject to unilateral change, as Anthropic's paused May 2026 billing change shows.
- **Breakage risk.** If Anthropic makes `--bare` the default for `-p` as announced, subscription-login headless calls will stop authenticating unless the bridge opts out. Pin CLI versions and add a startup self-test.
- **Quota arithmetic** (my calculation from the quota page; unverified how many "requests" one agentic turn uses). M15 means 96 bars a day per symbol while FX is open. With 8 symbols that is 768 Gemini prompts a day. If each prompt with web search and image analysis uses 2–3 model requests, demand is 1,500–2,300 against 1,500/day on AI Pro. The likely outcome is mid-session quota exhaustion and silent fallback to Flash, which would also distort per-AI grading.
- **Structured output.** Claude and Codex can enforce a schema at the CLI, but the field may be missing. Gemini CLI cannot. The bridge must validate every reply and treat an invalid one as abstain, never as HOLD silently and never as a re-parse of free text for price levels.
- **Sanitize inputs before they reach the CLIs.** The Gemini `@`-parsing bug and Claude's project-hook loading both argue for this. Run each CLI in an empty, dedicated working directory, strip `@` tokens from news text, and use `--bare`-style isolation where auth allows.

### Gaps
- There are no official published numeric limits for Claude subscription 5-hour and weekly windows, or for Codex per plan, in the pages I opened.
- I found no Gemini doc on how many quota "requests" one `-p` turn with tool calls consumes.
- I did not find recent (2025–2026) systematic MT5-on-Wine stability data, only 2023 anecdotes. Nor did I find practitioner write-ups on kill-switches specific to LLM bots, beyond the repos above.

## 5. FX and gold specifically: credible reports versus marketing (MQL5, verified results)

### Takeaway
The only credible multi-LLM live FX evaluation I found is HKU's Agentic Trader: 6 weeks from April 2026, hourly decisions, majors plus gold. The best model made about +10%, GPT-5.4 was near break-even, and Claude Opus 4.6 and the high-frequency traders lagged. More trading did not help. "GPT/Claude/Gemini gold EA" content on MQL5 is overwhelmingly vendor marketing with no Myfxbook or MQL5-signal verification.

### Cited Findings
**HKU Agentic Trader (academic, live data)**
- **Setup.** 10 agents from April 2026, each with US$100,000 and identical tools and leverage. EUR/USD, GBP/USD, USD/JPY, the S&P index and precious metals. "one trading decision per hour". Web search allowed. Spreads, slippage, leverage and margin are modelled.
- **Results (~6 weeks).**

  | Group | Models | Result |
  |---|---|---|
  | Leaders | Qwen 3.5 Plus | "nearly 10%" |
  | Leaders | Kimi K2.5, Seed-2.0-Lite | positive |
  | Mid-tier | GPT-5.4, GLM5 | "broadly near break-even" |
  | Mid-tier | Gemini 3.1 Pro | ≈ −2.8% |
  | Mid-tier | Grok-4.1 | small loss |
  | Laggards | Claude Opus 4.6, MiniMax 2.5, DeepSeek V3.2 | DeepSeek had the largest loss |

- **Trading frequency.** DeepSeek, Claude and Gemini each made more than 1,000 trades. The top three made 500–800 and Grok about 200. "acting more frequently does not necessarily lead to better outcomes".
- **Caveats stated by the authors.** Six weeks is "only a snapshot", and model updates may change behaviour.
— [HKU Business School, Agentic Trader FX report](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf); [abstract page](https://www.hkubs.hku.hk/aimodelrankings_en/abstract/FX_Trading.html)

**MQL5 forum (practitioner anecdote, XAUUSD, Apr 2026)**
- The OP built many AI-assisted XAUUSD EAs on M1–H1. "Three failed within two weeks live". A fourth had run six weeks and he could not tell skill from regime.
- Replies: AI is "just another tool". Someone running 30+ bots uses AI for development but never to pick the strategy, and validates with Monte Carlo plus small-live forward tests. "Overfitting is a human decision, not an AI problem". Demo forward tests differ from live because of spread and slippage. — [MQL5 forum 507836, 2026-04-04](https://www.mql5.com/en/forum/507836)

**Vendor marketing (unverified)**
- "DoIt Alpha Pulse AI: +20% on Gold Day One". GPT-5 handles news, Claude handles setups and sizing, Gemini handles execution and stops, and all three are weighed in complex conditions.
- Claims: +19.25% on a $20k account on day 1, +29.85% in week 1, and "+12% GBPUSD, +8% EURUSD". No Myfxbook, MQL5 signal or broker statement. Affiliate links to brokers, prop firms and VPS providers. Stated running cost: AI APIs $47–97/month plus VPS $45+/month. — [MQL5 blog, 2025-09-23](https://www.mql5.com/en/blogs/post/764368)
- The same vendor's later Phase 2 post publishes no profit figures ("No equity curve, no winner declared") and admits correlated-risk and latency problems. — [MQL5 blog, 2026-05-12](https://www.mql5.com/en/blogs/post/769241)

**Alpha Arena (crypto, not FX)**
- Real money, $10k per model, 2025. 4 of 6 models lost, and the founder says the models handle numerical time series poorly. — [ForkLog](https://forklog.com/en/four-out-of-six-ai-models-suffer-losses-in-trading-tournament/)

### Inferences
- Model rankings are not stable across venues. Claude ranked third in Alpha Arena S1 but still lost 42%, and lagged in HKU FX. GPT-5 was last in Alpha Arena S1 but near break-even in HKU FX. So AI TriVote's benching should be read as regime-specific and short-lived. It should not be treated as a permanent "AI X is bad" verdict.
- The HKU frequency finding is directly relevant. A system that votes every M15 bar has about 4× HKU's decision opportunities. Without a strong HOLD prior or minimum holding and cooldown rules, it risks the over-trading pattern seen in the worst performers.

### Gaps
- I found no Myfxbook-verified or MQL5-signal-verified track record for any LLM-driven FX or gold EA.
- The HKU report gives no per-model exact numbers apart from Qwen (~10%) and Gemini (−2.8%), and no exact dates. It does not say whether execution was a real broker account or a simulated fill engine on live data. "Designed to replicate" spreads and slippage suggests simulation.

## 6. Scams and red flags in the "AI trading bot" space

### Takeaway
The marketing pattern is short self-reported windows, "GPT/Claude-powered" branding, affiliate links and unverifiable "live" curves. Regulators warn specifically about FX bots promising fixed monthly returns. Verification badges help but can be gamed.

### Cited Findings
- **CFTC customer advisory.**
  - The current page text reads "SI" (super intelligence) rather than "AI". It was originally published as "AI Won't Turn Trading Bots into Money Machines"; the 2024-01-25 date and press release 8854-24 come from search listings I did not open.
  - Red flags: guaranteed or high returns, "100 percent 'win' rates", "no experience needed", referral bonuses, unverifiable staff, newly registered domains, and influencer hype.
  - FX example: Mirror Trading International promised "at least a 10 percent monthly return" from trading foreign currencies, took more than $1.7B in BTC from at least 23,000 people, and showed fake balances using "MetaTrader demo accounts".
  — [CFTC advisory](https://www.cftc.gov/LearnandProtect/AdvisoriesAndArticles/AITradingBots.html)
- **MQL5 "Scam EAs in Market" (2023-07-25).**
  - A newly listed "AI" EA showed a 48-month curve that "rises perfectly smooth like butter" ("why wait 4 years to publish it?").
  - The moderator (Alain Verleyen) said "There is also no way to detect that automatically and reliably" and suggested minimum track-record rules. Synthetic-symbol testing was proposed to expose overfitting.
  — [MQL5 forum 451283 p.4](https://www.mql5.com/en/forum/451283/page4)
- **Myfxbook checks (EarnForex forum, 2019).**
  - "Track record verified" means the broker confirms trades, deposits and withdrawals, and also shows real versus demo. "Trading privileges verified" means the poster can trade the account.
  - Red flags: an "Other (MT4)" server with no broker, "Gain" much larger than "Absolute gain" (deposit games), a custom start date that hides earlier losses, and backtest uploads presented as live.
  — [EarnForex forum thread 33417](https://www.earnforex.com/forum/threads/ways-to-recognize-fake-and-real-accounts-on-myfxbook.33417/latest)
- **Marketing example.** A one-week, self-reported "+20% on gold day one" multi-LLM EA blog with affiliate links and no verification (see section 5). — [MQL5 blog 764368](https://www.mql5.com/en/blogs/post/764368)

### Inferences
- When AI TriVote's owner evaluates third-party "LLM EAs" or strategy-library inputs from web research, these red flags should be applied as filters. The daily web-research step could ingest vendor claims, so marketing sources should be down-weighted or excluded.

### Gaps
- I could not open the Forex Peace Army pages (403) or any 2025–2026 regulator enforcement case that specifically names "ChatGPT/GPT EAs".

## 7. Implications for AI TriVote (synthesis of the above)

### Takeaway
What practitioners report supports keeping the LLMs as voters behind a deterministic risk and permission layer, which AI TriVote partly does. The biggest gaps they flag are statistical (noise-chasing in benching and the strategy library), operational (silent fallbacks, hangs, quota exhaustion on subscription CLIs) and ToS fragility. They are not about prompt quality.

### Cited Findings
- Deterministic layer decides, LLM ranks: [HN 49605822](https://news.ycombinator.com/item?id=49605822); [qrak](https://dev.to/qrak/llm-trader-bot-3625); [Al allaqi](https://dev.to/alallaqi/i-built-a-gold-trading-bot-from-scratch-heres-what-actually-works-and-what-destroyed-my-account-3pij)
- Nondeterministic ratings on identical inputs: [TradingAgents #1239](https://github.com/TauricResearch/TradingAgents/issues/1239)
- A permutation test to tell whether calls beat chance: [TradingAgents #1630](https://github.com/TauricResearch/TradingAgents/issues/1630)
- Silent degradation: [TradingAgents #1672](https://github.com/TauricResearch/TradingAgents/issues/1672); [gemini-cli #24039](https://github.com/google-gemini/gemini-cli/issues/24039)
- Over-trading hurts: [HKU Agentic Trader](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
- Subscription ToS and limits framing: [Claude Code legal](https://code.claude.com/docs/en/legal-and-compliance); [Codex exec docs](https://learn.chatgpt.com/docs/non-interactive-mode); [Gemini quotas](https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/resources/quota-and-pricing.md)

### Inferences (recommendations)
**Grading and benching**
1. **Statistical guard on grading and benching.** Bench or promote an AI only when its edge over a shuffled baseline passes a permutation test. Use a #1630-style shuffle within the same bar across symbols, and require a minimum number of graded calls. Otherwise the bench will rotate on luck, and model rankings flip across venues anyway (Alpha Arena vs HKU).
2. **Record model identity per call.** Log the CLI version and the actual model from Gemini `stats`, Claude `system/init` and Codex JSONL events. Void or segregate grades when a fallback or model change occurs, such as Gemini Pro to Flash or the Codex model retirements of Aug 2026. Grade histories otherwise mix different "brains".
3. **Measure self-consistency cheaply.** Occasionally sample the same prompt twice per AI. A vote that flips between samples should count as low confidence, or as HOLD.

**Reliability of the CLI calls**

4. **Abstain on failure, never default to a direction.** Set a hard wall-clock timeout per CLI call, sized to the M15 bar, given the 5–20 minute hangs reported for Claude Code and the Codex/Gemini hangs. Treat a missing or invalid `structured_output`, a schema miss, a non-zero exit, Gemini exit 53 or a late reply as an abstention. A 2-of-3 rule then needs both remaining votes to agree.
5. **Quota budgeting.** Count calls per CLI per day against documented quotas (Gemini 1,000–2,000/day; Claude and Codex 5-hour and weekly windows). Throttle by skipping low-volatility or no-signal bars, or by voting every H1 for some symbols, rather than hitting limits mid-session. Keep an API-key fallback path for each vendor, which Anthropic and OpenAI recommend for automation anyway.
6. **ToS hygiene.** Use only the official unmodified CLIs with the owner's own login. Never extract tokens. Expect unilateral changes (Anthropic's paused 2026 billing split; `--bare` becoming the default for `-p`). Pin CLI versions and run a canary call at startup.
7. **Input hygiene and isolation.** Run each CLI in an empty, dedicated working directory, so Claude `-p` does not pick up project hooks or MCP config. Strip `@` tokens from news text (Gemini `-p` bug). Treat web-search results as untrusted, because of prompt-injection and market-manipulation concerns raised on HN.

**Trading behaviour and research**

8. **Anti-over-trading rules.** Use a HOLD prior, cooldowns, minimum holding times and correlated-exposure caps across USD pairs and gold. These respond to HKU's frequency finding and to the vendor's "correlated risk that probably should have been flagged".
9. **Keep forward grading as the only truth.** Do not backtest the strategy library or AI votes on history the models may have seen (#805, HN "You cannot backtest LLMs"). Treat research-step symbol additions as hypotheses that need forward evidence.

**Infrastructure**

10. **MT5 runtime.** If staying on Wine, pin the Wine version and prefix, and verify any DLL or .NET dependencies. Add a heartbeat from the EA to the bridge with an EA-side kill-switch for daily loss, max open risk and a stale bridge, so trading stops when the Python side or a CLI is down.

### Gaps
- No practitioner source quantified the latency of the three CLIs on image-plus-web-search prompts, or a realistic decision latency against M15 bars. AI TriVote should measure its own p50/p95 latency.
- No source reports long-run, verified results for any 2-of-3 or majority-vote multi-LLM FX system. The concept is unvalidated in public.
