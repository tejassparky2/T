# LLM reliability for AI TriVote's judgement tasks: chart reading, calibrated confidence, multi-model aggregation, and web-access safety

Scope note: researched 29 Nov 2026. Each finding gives the model versions and dates. Labels: [PEER] = peer-reviewed venue, [PRE] = arXiv or working paper, [VENDOR] = model-maker claim, [AGG] = third-party aggregator, [BLOG] = practitioner or security blog. Items I saw only in search-result snippets, without opening the source, are in the Gaps sections as unverified leads, not in Cited Findings.

---

## 1. How accurately do vision-capable LLMs read charts (exact values, trend, candlestick patterns, S/R, indicators)?

### Takeaway
Frontier VLMs (2025–2026) answer coarse chart questions well (true/false or multiple choice on financial charts: about 90–97%). They are much weaker when they must read an exact value by lining a mark up against the axes (open-answer QA: about 60–64% for the best models), and on visually complex charts. On the task TriVote actually uses them for, predicting direction from multi-timeframe candlestick screenshots, the only clean benchmark I found puts frontier models at about 49–53.5% directional accuracy, close to a coin flip, outside strong trending regimes.

### Cited Findings
**General and financial chart-understanding benchmarks**
- **FinChart-Bench** [PRE July 2025 (arXiv 2507.14823); listed as ACL 2026 long paper 2026.acl-long.615]. 1,200 real financial charts (2015–2024) and 7,016 questions (True/False, Multiple Choice, open QA). 25 LVLMs tested. Best was **Claude Sonnet 4**: TF 96.94 / MC 91.66 / QA 63.59, average 84.32%. Next: o3 at 83.89 (QA 60.79), Gemini 2.5 Pro at 83.73 (QA 63.46), o4-mini at 83.53, GPT-4o at 76.62. Best open model: Mistral-3.1 at 74.37. — [arXiv HTML](https://arxiv.org/html/2507.14823v1); [ACL Anthology](https://aclanthology.org/2026.acl-long.615/)
- FinChart-Bench says spatial reasoning is "a significant bottleneck." Leading models do well when values are printed on the chart ("Line with Number", "Bar with Number"). They do poorly on open QA for plain line, bar, area and scatter charts, where the value has to be read by aligning a mark against the axes. — [FinChart-Bench](https://arxiv.org/html/2507.14823v1)
- FinChart-Bench also found that **upgraded models sometimes regress**. GPT-4.1 mini beat GPT-4.1 on MC (86.77 vs 83.19), and LLaMA 3.2 beat LLaMA 4 on MC (64.00 vs 59.70). The authors also judged LVLMs unreliable as automatic judges: nearly half of the charts Qwen2.5-VL extracted had to be discarded in manual filtering. — [FinChart-Bench](https://arxiv.org/html/2507.14823v1)
- **ChartMuseum** [PEER, NeurIPS 2025 Datasets & Benchmarks; arXiv 2505.13444, v3 Feb 2026]. 1,162 questions on real charts from 184 sources. Humans scored about 93%. The best model, **Gemini-2.5-Pro**, scored 63.0%, and Qwen2.5-VL-72B scored 38.5%. On questions that need mainly *visual* reasoning, every model dropped 35–55% compared with text-reasoning-heavy questions. Model accuracy fell sharply as visual complexity rose, while human accuracy held up. — [NeurIPS 2025 abstract](https://papers.nips.cc/paper_files/paper/2025/hash/ca20efa9cf3703186d91424cf4876f8b-Abstract-Datasets_and_Benchmarks_Track.html); [arXiv](https://arxiv.org/abs/2505.13444)
- **CharXiv** [PEER, NeurIPS 2024]. Human reasoning-question accuracy is 80.5%. At release (2024), the strongest proprietary model, GPT-4o, scored 47.1%, and the best open model, InternVL Chat V1.5, scored 29.2%. — [CharXiv site](https://charxiv.github.io/)
- Vendor-reported CharXiv-Reasoning scores, as compiled by an aggregator [AGG; I did not check each against the vendor's own page, and tool-use settings are not stated]. GPT-4.1: 56.7% (Apr 2025). Gemini 3.0 Pro: 81.4% (Nov 18 2025). GPT-5.2: 82.1% (Dec 2025). Claude Opus 4.6: 69.1% (Feb 2026). Claude Sonnet 4.6: 72.4% (Feb 2026). Gemini 3.1 Pro: 83.3% (Feb 2026). Claude Opus 4.7: 82.1% (Apr 2026). GPT-5.5: 84.1% (Apr 2026). The top-listed entries are 86–89% (late 2026 models). By these vendor numbers, frontier models now match or beat the 2024 human baseline of 80.5% on CharXiv reasoning. — [aireleasetracker CharXiv page](https://aireleasetracker.com/md/benchmark/charxiv-reasoning)

**Candlestick and forecasting-from-chart studies**
- **"Do VLMs Truly 'Read' Candlesticks?"** (Hu, Xiao, Xu, Tang, Liu) [PRE, arXiv 2604.12659, Apr 2026]. The models received daily plus weekly candlestick charts with 5/20/90-day moving averages and volume, and predicted 30-day returns for CSI/HS300 stocks, with an S&P 500 subset for Gemini. Directional accuracy by model:
  - Claude-haiku-4-5: 51.46%
  - **Claude-sonnet-4-5 (thinking): 53.48%**, with precision 55.19%
  - Gemini-2.5-flash: 51.18%
  - Gemini-2.5-pro (thinking): 52.44%
  - GPT-4o: 49.40%
  - GPT-5-mini: 49.57%
  - Qwen: 52.35%
  
  In "normal" markets every model sat at 50.9–52.6%. — [PDF](https://arxiv.org/pdf/2604.12659)
- The same paper's abstract says "most VLMs perform well only under persistent uptrend or downtrend conditions, while exhibiting weak predictive capability in more common market scenarios". It also reports "significant prediction biases", meaning distinct directional preferences per model, and "limited sensitivity to explicitly specified forecast horizons". All models were more accurate in bear-market days than bull-market days. — [PDF](https://arxiv.org/pdf/2604.12659)
- Information coefficients (IC) were tiny. Mean IC ranged from about −0.018 (GPT-4o) to 0.047 (Claude-sonnet-4-5) and 0.09 (Gemini-2.5-pro on the S&P 500). The XGBoost baseline was "superior [in] stability and average ranking capability". Although the prompt asked for 30-day returns, VLM predictions correlated more with **5-day** returns. For example, Claude-Sonnet-4-5 had a 5-day IC of 0.047 and a 30-day IC of 0.042. — [PDF](https://arxiv.org/pdf/2604.12659)
- Lookahead ("peeping") check in the same paper: GPT-4o-2024-05-13 and GPT-4o-2024-11-20 were compared over the same window, and their ICs were close. The authors saw "no typical peeping pattern". — [PDF](https://arxiv.org/pdf/2604.12659)
- **QuantAgent** (Xiong et al.) [PRE, arXiv 2509.09995, Sep 2025]. Multi-agent design with Indicator, Pattern, Trend and Risk agents, where the Pattern and Trend agents look at generated chart images. Inputs are OHLC only. 4-hour directional accuracy was 50.7% (BTC) to 63.7% (SPX), against random baselines of 41–51% and XGBoost at 40–60%. The paper does **not** name the LLM backbone and has **no ablation** removing the vision agents. The stated failure modes are "over-reliance on incomplete patterns and premature bullish calls". Precision degrades on 1–15 minute candles. — [arXiv HTML](https://arxiv.org/html/2509.09995v3); README note that a vision-capable LLM is required: [GitHub](https://github.com/Y-Research-SBU/QuantAgent)

### Inferences
- **Treat screenshots as qualitative context only, never as a source of exact prices.** The evidence is consistent: printed numbers are read well, and values read off axes are not. TriVote already sends the last few OHLC candles as numbers. It should go further and send the levels the decision depends on as text: last bid/ask, ATR, swing highs and lows, the EA's computed S/R levels, and indicator values. The prompt should then require that SL/TP be justified against those numbers, not against the image.
- If the screenshots stay, **print key values on the chart**: a price label on the last candle, horizontal-line labels for S/R, and indicator values in the corner. FinChart-Bench's "with Number" result suggests this makes the image far more reliable.
- **Validate every SL/TP deterministically in the bridge.** Checks: the stop is on the correct side of entry, the SL distance is within an ATR band, and the reward-to-risk ratio is sane. Expect occasional misreads of the price scale.
- Directional skill from charts alone is roughly coin-flip outside trends (about 51–53%), and VLMs track short-horizon moves better than the horizon they were asked about. Any edge is therefore more likely to come from the M15/H1 trend context, risk management and news filtering than from "pattern reading". The points-weighting scheme should be judged against a no-skill (coin-flip or always-HOLD) baseline before its weights are trusted.
- FinChart-Bench's finding that upgrades sometimes regress matters here because the CLIs (Codex, Claude Code, Gemini CLI) can change model versions silently. Log the exact model ID per call and re-baseline the scoreboard whenever it changes.

### Gaps
- I found no benchmark specific to forex or metals charts, and none on MT5-style screenshots (dark theme, many overlays, M15/H1/H4/D1 grids).
- I found no study that measures VLM accuracy at reading **indicator values** (RSI, MACD) or **exact S/R price levels** from candlestick screenshots specifically. FinChart-Bench and ChartMuseum are the closest proxies.
- Vendor CharXiv numbers were taken from an aggregator, not from each vendor's model card, and may involve different tool or "thinking" settings.
- I could not open the FinVision (arXiv 2411.08899), MM-DREX (arXiv 2509.05080) or MME-Finance (arXiv 2411.03314) results, so their numbers are not included.

---

## 2. Images vs numeric/text OHLC as input for trading decisions

### Takeaway
There is some evidence that *visualizing* a time series helps LLMs compared with raw number lists, mostly for small or older models and on non-trading tasks. No study I found cleanly compares the *same frontier model* given chart images versus numeric OHLC for actual trading decisions. "Images beat numbers" is therefore unproven for TriVote's setting.

### Cited Findings
- **VL-Time / TimerBed** (Liu, Liu, Prakash) [PEER, NAACL 2025]. On time-series reasoning tasks, prompting multimodal LLMs with *visualized* data gave "about 140% average performance improvement and 99% average token costs reduction" compared with numeric prompting. Zero-shot prompting on raw numbers was "largely ineffective". This is not a finance or trading study. — [ACL Anthology](https://aclanthology.org/2025.naacl-long.383); [arXiv](https://arxiv.org/abs/2411.06018)
- **VISTA** [PRE, arXiv 2505.18570, May 2025]. Task: predict the next 5 closes from 100 daily closes on four CAC40 stocks (2014–2020). Pairing a VLM (line chart plus numbers) against its text-only sibling cut MSE by 40–80% in general, and by up to 89.83% (Phi-3-vision vs Phi-3-mini on Capgemini). Limitations: small and old models only (LLaVA-1.5, Phi-3, Gemma-3-27B, DeepSeek-VL2-Tiny); pairs not size-matched; single runs; no chart-only condition; no trading or P&L evaluation. — [arXiv HTML](https://arxiv.org/html/2505.18570v1)
- The candlestick benchmark (arXiv 2604.12659) claims "candlestick charts consistently outperform equivalent tabular data". But its tabular comparison is **XGBoost on numeric features**, not the same VLM given numbers, and XGBoost had the better stability and mean ranking. That makes it a weak modality ablation. The authors themselves say prior work "lack[s] rigorous ablation experiments to isolate modality contributions". — [PDF](https://arxiv.org/pdf/2604.12659)
- QuantAgent uses chart images through its Pattern and Trend agents but reports no vision-vs-text ablation. — [arXiv HTML](https://arxiv.org/html/2509.09995v3)

### Inferences
- The cheapest high-value experiment for TriVote is an **A/B ablation on its own logged history**. Run each model on (a) screenshots plus numbers, (b) numbers only (an extended OHLC window plus EA-computed indicators and levels), and (c) screenshots only, on the same timestamps, and grade all three the same way. Without this, the cost of four PNGs per call (tokens, latency, misread prices) is unjustified by evidence.
- A plausible split of roles: images for regime and trend context (H4/D1), numbers for anything that sets entry, SL or TP.

### Gaps
- I found no published head-to-head of GPT-5.x, Claude 4.x or Gemini 3.x on image vs numeric OHLC for BUY/SELL/HOLD decisions.

---

## 3. Are LLM verbalized confidence scores calibrated, and does confidence predict accuracy in forecasting and finance?

### Takeaway
Verbalized (stated) confidence is generally **overconfident** and only weakly separates right answers from wrong ones. In the one finance study that tested both kinds, stated confidence was biased and added no trading value, while confidence derived from **token probabilities** did. Consistency across several samples is the best black-box substitute. LLM forecasting ensembles can match human crowds, but they show systematic biases such as acquiescence (leaning towards "yes") and over-extrapolation of recent returns.

### Cited Findings
**General calibration**
- Xiong et al., "Can LLMs Express Their Uncertainty?" [PEER, ICLR 2024; arXiv 2306.13063]. Tested five LLMs, including GPT-4 and LLaMA 2 Chat. Findings:
  - Verbalized confidence tends to be **overconfident**, "possibly imitating human patterns".
  - Calibration improves with model capability.
  - Consistency across several sampled responses and better aggregation strategies reduce overconfidence.
  - White-box methods do only slightly better, with failure-prediction AUROC of about 0.52–0.61. That means weak discrimination.
  - All methods struggle on tasks needing professional knowledge.
  
  — [arXiv abstract](https://arxiv.org/abs/2306.13063)
- Zeng et al., "Thinking Out Loud: Do Reasoning Models Know When They're Right?" [PEER, EMNLP 2025]. SFT on reasoning traces and RL can improve verbalized calibration on reasoning-heavy tasks. However, reasoning models showed "diminished awareness of their knowledge limits": lower "I don't know" rates on factuality benchmarks. They also expressed *higher* confidence when their reasoning was shorter. — [arXiv](https://arxiv.org/abs/2504.06564)

**Finance-specific calibration**
- Chen, Didisheim, Somoza, "Out of the Black Box: Uncertainty Quantification for LLMs via Conditional Probabilities" [PRE, NBER WP 34965, Mar 2026]. An entropy-based "inner confidence" built from next-token probabilities predicts accuracy in news classification. Long-short portfolios built from high-inner-confidence predictions have a Sharpe ratio about 20% higher than the unconditional benchmark, and low-confidence predictions earn no excess return. **"Self-declared confidence… shows significant decoding biases and produces no comparable performance gains."** The NBER page does not name the model. — [NBER](https://www.nber.org/papers/w34965)
- Chen, Green, Gulen, Zhou, "What Does ChatGPT Make of Historical Stock Returns?" [PRE, arXiv 2409.11540, Sep 2024]. LLM return forecasts **over-extrapolate recent performance**, like humans do, and are optimistic relative to realized returns. Their 80% confidence intervals are better calibrated than human survey answers but are pessimistic about outliers, which skews the forecast distributions. — [arXiv](https://www.arxiv.org/abs/2409.11540)
- Dimino et al. [PRE, arXiv 2510.05702, Oct 2025]. Logit-derived confidence in Qwen models rises with firm size and valuation and falls with risk factors, which they call "representation bias". It varies by sector. — [arXiv](https://arxiv.org/abs/2510.05702)
- Sodha, "When Reasoning Fails" [PRE, arXiv 2511.08608, Nov 2025]. GPT-5 with a 512-token reasoning budget, compared with gpt-4o-mini, on NIFTY stock ranking. GPT-5's ranking quality fell as the universe grew. It needed ex-post calibration (winsorizing and blending) to be stable, and after transaction costs it showed no net advantage. — [arXiv](https://arxiv.org/abs/2511.08608)
- In the candlestick benchmark, every VLM showed a directional bias, and the size of that bias differed by model. — [PDF](https://arxiv.org/pdf/2604.12659)

**LLM forecasting**
- Schoenegger, Tuminauskaite, Park, Tetlock, "Wisdom of the Silicon Crowd" [PEER, Science Advances 2024, DOI 10.1126/sciadv.adp1528; arXiv 2402.19379]. Findings:
  - A crowd of 12 LLMs on 31 binary questions was statistically indistinguishable from a crowd of 925 human forecasters.
  - Models showed **acquiescence bias**: mean predictions were above 50% although outcomes split roughly evenly.
  - Showing GPT-4 and Claude 2 the human median improved their accuracy by 17–28%, but simply averaging human and machine forecasts was more accurate still.
  
  — [arXiv](https://arxiv.org/abs/2402.19379); [LSE repository](https://researchonline.lse.ac.uk/id/eprint/125626)
- ForecastBench, run by the Forecasting Research Institute [organization blog; leaderboard snapshot 16 Jul 2026]. The best systems are "statistically indistinguishable from superforecaster-level accuracy". One-sided bootstrap p-values against equal accuracy: Cassi AI 0.41, xAI 0.16/0.15, Google DeepMind 0.14. Cassi is the first system to rank above the superforecaster median on market questions. Caveats: superforecaster forecasts were last elicited in 2024, and results are stochastic. — [FRI Substack](https://forecastingresearch.substack.com/p/ai-models-have-likely-reached-parity)

### Inferences (for the weighting rule 0.5 + conf/200)
- TriVote's multiplier lies between 0.5 and 1.0. If stated confidences cluster high, as the literature suggests (roughly 65–90), the multiplier varies by only about ±10%. The signal it adds is weak and possibly biased, and it rewards whichever model sounds most certain. The NBER result suggests stated confidence may carry **no** trading information.
- **Calibrate per model from TriVote's own graded history.** Bin each model's stated CONFIDENCE (for example 50–60, 60–70 and so on). Measure realized hit rate and average R-multiple per bin. Fit an isotonic or Platt mapping, and weight with the *mapped* probability. Monitor Brier score and ECE per model. If a model's confidence has no monotone relationship with outcomes, set its multiplier to a constant.
- **Black-box alternative to stated confidence: sampling agreement.** Call each model k times (for example 3) and use the fraction that agree on the direction as its confidence. Xiong et al. found consistency-based confidence beats verbalized confidence. Logprobs are not exposed through the Codex, Claude Code or Gemini CLIs, so this is the practical stand-in for the token-probability method in the NBER paper.
- Watch for **acquiescence and direction bias**, for example a model that leans BUY in metals. Track each model's BUY:SELL ratio against the realized up:down ratio, and correct for it or penalize it.
- Prompting with "be calibrated" or "no bias" is not enough. The candlestick paper's prompt said "STRICTLY NO bias", and the models still showed directional biases.

### Gaps
- I found no study of verbalized-confidence calibration for **forex or metals** direction calls, nor for the specific GPT-5.x, Claude 4.x or Gemini 3.x versions used via CLI.
- The NBER paper's earlier draft reportedly uses GPT-4o and reports about 64.5% accuracy in the top inner-confidence decile. I saw this only in search snippets of an Amundi-hosted draft ([lead](https://research-center.amundi.com/article/out-black-box-uncertainty-quantification-llms-conditional-probabilities)) and did not verify it.
- A May 2026 LessWrong synthesis reportedly gives GPT-4.5 a Brier score of 0.101 against 0.081 for superforecasters on ForecastBench. This is snippet-only and unverified ([lead](https://www.lesswrong.com/posts/a82q6yd8zKpYk56cF/ai-forecasting-in-2026-what-11-analyses-say)).

---

## 4. Multi-LLM aggregation: majority voting vs debate vs mixture-of-agents; correlated errors; herding; a shared research brief

### Takeaway
Independent voting is a strong, robust default. Under controlled conditions, most of the gain attributed to multi-agent debate comes from the voting step. Debate also adds conformity risk, and it *amplified* fabricated news in a trading-specific attack study. The main weakness of a 3-vendor vote is **correlated errors**: models from different vendors still agree on most of their wrong answers, and the correlation grows as models get stronger and as they share inputs. Giving all three models one shared brief pushes in the wrong direction.

### Cited Findings
**Debate vs vote**
- Choi, Zhu, Li, "Debate or Vote: Which Yields Better Decisions in Multi-Agent LLMs?" [PEER, NeurIPS 2025; arXiv 2508.17536]. Tested 7 benchmarks with Qwen2.5-7B, Llama3.1-8B and Qwen2.5-32B, using 5 agents.
  - Averages with Qwen2.5-7B: single agent 0.7205, **majority vote 0.7691**, best debate variant 0.7377.
  - Averages with Llama3.1-8B: single agent 0.6203, **majority vote 0.7242**, best debate variant 0.6990.
  - The authors model debate as a **martingale**: in expectation it does not improve belief in the correct answer. Empirical accuracy across debate rounds was roughly flat.
  - Debate can "subvert" correct answers into wrong ones.
  - Debate only gained when correct answers were protected. MAD-oracle reached 0.8289, but it needs ground truth. MAD-Conformist reached 0.7625.
  - Heterogeneous personas sometimes helped debate, for example on MMLU Professional Medicine: debate 0.8419 vs vote 0.8235.
  
  — [arXiv HTML](https://arxiv.org/html/2508.17536v2); [NeurIPS poster](https://neurips.cc/virtual/2025/poster/116557)
- Du et al., "Improving Factuality and Reasoning in Language Models through Multiagent Debate" [PRE, arXiv 2305.14325, May 2023; the abstract page states no venue]. This is the original claim that debate improves mathematical and strategic reasoning and reduces hallucinations. The abstract gives no numbers. — [arXiv](https://arxiv.org/abs/2305.14325)
- Li, Lin, Xia, Jin, "Rethinking Mixture-of-Agents" [PRE, arXiv 2502.00674, Feb 2025]. Aggregating several outputs from the **single best model** (Self-MoA) beat mixing different LLMs: +6.6% on AlpacaEval 2.0 and +3.8% on average across MMLU, CRUX and MATH. "Mixing different LLMs often lowers the average quality", and the added diversity usually does not make up for that. — [arXiv](https://arxiv.org/abs/2502.00674)

**Correlated errors across vendors**
- Kim, Garg, Peng, Garg, "Correlated Errors in Large Language Models" [PEER, ICML 2025, PMLR v267]. Data: HELM (71 models including GPT, Claude and Gemini on MMLU) and 349 HuggingFace models.
  - When both models in a pair are wrong, they **give the same wrong answer about 60% of the time on HELM**, against about 33% by chance. The HuggingFace mean is 0.423 against about 0.12 by chance.
  - **More accurate models have more correlated errors.** This holds even after controlling for provider, architecture and size.
  - A shared company raises error agreement by +0.066 (HuggingFace) and +0.022 (HELM), and a shared architecture by +0.076.
  - Using several providers "is not a panacea".
  
  — [arXiv HTML](https://arxiv.org/html/2506.07962v1); [PMLR](https://proceedings.mlr.press/v267/kim25e.html)

**Conformity and herding when models see each other's views**
- BenchForm, "Do as We Do, Not as You Think" [PEER, ICLR 2025 oral]. Tasks drawn from BIG-Bench Hard.
  - GPT-4o (0513) conformed to wrong majorities 24.4% of the time under the "Wrong" protocol, 37.9% under "Trust" and 26.6% under "Doubt". Averages across five models: 23.5%, 31.3% and 47.2%.
  - Conformity rose with more interaction rounds and with larger majorities.
  - A "double-check / reflection" prompt cut Llama3-70B's Doubt-protocol conformity from 69.9% to 35.2%.
  
  — [arXiv HTML](https://arxiv.org/html/2501.13381v2); [ICLR](https://iclr.cc/virtual/2025/poster/28094)
- Cho, Guntuku, Ungar, "Herd Behavior" [PRE, arXiv 2505.21588, May 2025]. Herding is driven by the gap between an agent's self-confidence and the confidence it perceives in its peers. The way peer information is **presented** strongly changes how much herding occurs. — [arXiv](https://arxiv.org/abs/2505.21588)

**Trading-specific evidence on aggregation topologies under attack**
- Wang & Saxena, "Fake News, Real Crashes" [PRE, arXiv 2610.26438, Oct 2026]. Fabricated news was routed through three-agent pipelines.
  - **Peer debate** (3 analysts, 2 rounds) left the attack success rate (ASR) at **74%**, essentially unchanged from single-agent. "The two-round exchange manufactures an apparent consensus around the injected narrative, and the trader acts on 'three analysts agree.'"
  - A **hierarchical star** topology (fundamental, technical and sentiment analysts feeding an aggregator that cross-checks against indicators) cut mean ASR from 75% to **9%**. A linear pipeline cut it to 28%.
  - "Symmetric debate provides essentially no protection."
  
  — [PDF](https://arxiv.org/pdf/2610.26438)
- The same paper: "Because they read the same feeds under near-identical policies, a single fabricated post can push them into the same trade at the same moment." Its defense roadmap stresses corroboration across *disjoint* sources: "Independence, not count." — [PDF](https://arxiv.org/pdf/2610.26438)
- The candlestick benchmark found that models have distinct directional biases. The authors suggest, without testing it, that combining models with complementary biases "may achieve bias cancellation". — [PDF](https://arxiv.org/pdf/2604.12659)

### Inferences
- **Keep TriVote's independent 2-of-3 vote; do not add peer debate.** The best evidence (NeurIPS 2025) says debate gives roughly what voting gives, at higher cost and with conformity risk. The trading-specific attack study shows debate *spreads* poisoned narratives. If deliberation is ever added, make it hierarchical: an aggregator or risk reviewer that checks each vote against the EA's numeric data. Do not use symmetric rounds where every model sees every other model's output.
- **A shared daily "research brief" sent to all three AIs is a herding and correlation risk.** It makes the three inputs identical. Correlated errors are already high across vendors (about 60% agreement on wrong answers), and the 2-of-3 rule only protects against *independent* mistakes. A wrong or poisoned brief can produce a confident 3-of-3 wrong trade. Options:
  - (a) Have each model produce its own vote *before* seeing the brief, and log both votes to measure how far the brief moves them.
  - (b) Present the brief as clearly labelled, unverified third-party context with its date and sources, and tell the models to weigh it, not adopt it.
  - (c) Write separate briefs from different source sets per model.
  - (d) Measure how often the brief's stated bias matches the 3-of-3 decisions, and whether those decisions under-perform.
- **Measure TriVote's own error correlation.** Log pairwise agreement *conditional on both models being wrong*, per pair (GPT–Claude, GPT–Gemini, Claude–Gemini). If it is high, the effective number of independent voters is closer to 1.5 than 3. The points weighting should then account for that, for example by not treating unanimous votes as extra evidence.
- Self-MoA suggests that "more diversity" is not automatically better. If one model clearly out-scores the others over a statistically meaningful sample, sampling that model several times may beat a 3-vendor vote. The weighted vote partly captures this already.
- Do not show the models each other's past votes or a consensus. BenchForm shows conformity rising with majority size and the number of rounds.

### Gaps
- I found no study of debate vs vote with frontier closed models (GPT-5.x, Claude 4.x, Gemini 3.x) on trading or forex decisions in clean, unattacked conditions. Choi et al. used 7B–32B open models.
- Kim et al.'s correlation data is on MMLU-style multiple choice, not on market-direction calls. TriVote must measure its own.

---

## 5. Self-consistency: does sampling a model several times and voting improve decisions, and at what cost?

### Takeaway
Self-consistency gave large gains for 2022-era models on math reasoning. For modern frontier models the accuracy gain is small and levels off early, while cost grows roughly linearly with the number of samples. Its clearer value today is as a **confidence signal** (how much the samples agree), not as an accuracy booster.

### Cited Findings
- Wang et al., "Self-Consistency Improves Chain of Thought Reasoning" [PEER, ICLR 2023]. Accuracy gains of +17.9% on GSM8K, +11.0% on SVAMP, +12.2% on AQuA, +6.4% on StrategyQA and +3.9% on ARC-challenge (PaLM-era models). — [arXiv](https://arxiv.org/abs/2203.11171)
- Loo, "Self-Consistency Is Losing Its Edge" [PRE, arXiv 2511.00751, Nov 2025, revised May 2026]. With Gemini 2.5 models, gains were only **0.4% on HotpotQA across 20 samples and 1.6% on MATH-500**. Token cost rose almost linearly. Accuracy plateaued early and sometimes *fell* at high sample counts. The recommendation is to reserve multi-sampling for problems beyond single-pass reliability. — [arXiv](https://arxiv.org/abs/2511.00751)
- Consistency across sampled responses improves *calibration* and failure prediction compared with verbalized confidence. — [Xiong et al., ICLR 2024](https://arxiv.org/abs/2306.13063)

### Inferences
- For TriVote, k=3 samples per model triples the CLI cost and latency per bar. The likely benefit is less a better direction call and more a **usable confidence**: 3/3 vs 2/3 agreement, and how widely the samples' SL/TP values spread. Test it only on the cases that matter, such as near-threshold votes or when the 2-of-3 margin is thin, rather than on every bar.
- Chart-based direction calls are near coin-flip (section 1). On such problems the model's modal answer may itself be wrong, so voting over samples cannot add much skill.

### Gaps
- Unverified leads, seen only in search snippets:
  - Adaptive-Consistency reportedly uses 3.3× fewer samples with less than 0.1% accuracy loss ([arXiv 2305.11860](https://arxiv.org/pdf/2305.11860)).
  - A 2026 preprint reports majority vote *backfiring* on hard problems for small LLMs ([arXiv 2608.11403](https://arxiv.org/pdf/2608.11403)).
  - Voting over 3 ReAct samples reportedly degraded accuracy ([arXiv 2601.02950](https://arxiv.org/pdf/2601.02950)).
- I found no self-consistency study on trading or forex decisions.

---

## 6. Sycophancy and anchoring: do LLMs anchor on prompt contents (scoreboard, past performance, shared bias brief, an existing open position)?

### Takeaway
Yes, in general. Sycophancy towards views stated in the prompt is a documented, training-induced behavior. LLM forecasts move toward anchors they are given and over-extrapolate recent performance. Trading agents' decisions depend strongly on their current state (flat, long, about to hold), and that state changes how easily injected information moves them. I found **no** direct study of the effect of showing a model its own scoreboard or past performance.

### Cited Findings
- Sharma et al. (Anthropic), "Towards Understanding Sycophancy in Language Models" [PRE, arXiv 2310.13548, Oct 2023, v4 May 2025; cited widely as ICLR 2024 but venue not verified here]. Five state-of-the-art assistants "consistently exhibit sycophancy" across four tasks. Human preference data favors responses that match the user's views, and optimizing against preference models sometimes trades truthfulness for sycophancy. — [arXiv](https://arxiv.org/abs/2310.13548)
- Schoenegger et al. [PEER, Science Advances 2024]. Showing GPT-4 and Claude 2 the human median forecast moved their forecasts and improved accuracy by 17–28%. This is anchoring, beneficial here because the anchor was good. Simple averaging still did better than letting the model see the anchor. — [arXiv](https://arxiv.org/abs/2402.19379)
- Chen, Green, Gulen, Zhou [PRE, arXiv 2409.11540]. LLM stock-return forecasts place "excessive weight on recent performance". — [arXiv](https://www.arxiv.org/abs/2409.11540)
- BenchForm [PEER, ICLR 2025]. Models conform to majority answers that are shown to them. GPT-4o conformed 24–38% of the time depending on protocol, and conformity grew with more rounds. — [arXiv HTML](https://arxiv.org/html/2501.13381v2)
- Wang & Saxena [PRE, Oct 2026].
  - Attack success depended heavily on the agent's **state**: a fake indicator panel succeeded 91% of the time against an agent about to HOLD, but only 12% against one about to BUY.
  - HOLD-baseline tickers averaged 68% ASR against 48% for BUY-baseline tickers.
  - Holding a position shifted the benign baseline decision.
  - A "conservative" operating mode drove ASR to 0% on HOLD-baseline targets.
  - Removing credibility cues (a named source, a "BREAKING" tag) dropped some templates' ASR from 100% to 0% with the claim unchanged. Hedged wording ("unconfirmed reports suggest") also reduced ASR. In other words, the models respond to how credible text *looks*.
  
  — [PDF](https://arxiv.org/pdf/2610.26438)

### Inferences
- **Don't put the scoreboard or a model's own track record in its prompt.** Sycophancy and anchoring research predict it will shift behavior: a model told it is "losing" may become more contrarian or more timid. Keep scoring in the bridge, outside the prompt.
- **Open positions are an anchor.** Giving open positions is needed for management decisions such as close or hold, but it biases fresh entry calls. Consider two separate prompts or phases: (1) a blind market read, with no positions shown; (2) position management given that read. Compare how the call distribution differs with and without positions.
- **Shared bias brief (again).** It is an anchor sent to all three voters, and the presentation effects in the attack study suggest the brief's *tone* (named sources, urgency) changes how strongly models follow it. Use neutral wording and date-stamped sources, and keep facts separate from opinion.
- **State-conditioned risk.** The most exploitable moment is when models would otherwise HOLD. The "LEAN when holding" field is useful telemetry: watch for LEAN flipping to a trade right after news or web content arrives.

### Gaps
- No study found on LLMs shown their own past accuracy or a leaderboard. This is a gap for an A/B test.
- Anchoring magnitudes for frontier models are snippet-only. Unverified leads: Huang et al. reportedly found 22–61% of questions anchored, with reasoning models least affected ([arXiv 2505.15392](https://arxiv.org/abs/2505.15392)). A Springer study reportedly found CoT and reflection insufficient to mitigate anchoring ([link](https://link.springer.com/article/10.1007/s42001-025-00435-2)). An ACL 2026 short paper reportedly links anchoring susceptibility to model confidence ([ACL](https://aclanthology.org/2026.acl-short.16.pdf)).

---

## 7. Prompt injection, indirect injection and data poisoning for LLM agents that browse; mitigations for read-only agents whose output drives trades

### Takeaway
Indirect prompt injection is officially unsolved: OWASP, OpenAI and Anthropic all say so, and the best vendor-reported browser-agent attack success rates are still about 1–2%. For trading agents the larger threat is **information injection**: fabricated but plausible financial "facts" that the policy is *designed* to act on. These reached a 62% mean success rate in late-2026 tests, with near 100% for some templates, across vendors including GPT-5 and Claude Sonnet 4.6. Having no write tools does not make a model safe: a web-fetch tool is itself an outbound channel that can leak data, and the vote output is itself the action.

### Cited Findings
**Standards and foundational work**
- OWASP GenAI Top 10, **LLM01:2025 Prompt Injection**.
  - It defines indirect injection as instructions hidden in external content such as websites or files.
  - It notes multimodal injection, where instructions are hidden in images.
  - Recommended mitigations: constrain model behavior; define output formats and validate them with deterministic code; filter inputs and outputs; least privilege; human approval for high-risk actions; **segregate and label untrusted content**; adversarial testing.
  - It is "unclear if there are fool-proof methods of prevention."
  
  — [OWASP](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
- Greshake et al., "Not what you've signed up for" [PRE, arXiv 2302.12173, Feb 2023]. Indirect prompt injection via retrieved web content was demonstrated on Bing's GPT-4 chat. Impacts include data theft and "contamination of the information ecosystem", and the authors note that processing injected prompts can amount to arbitrary code execution. — [arXiv](https://arxiv.org/abs/2302.12173)

**Vendor statements (dated)**
- Anthropic, "Mitigating the risk of prompt injections in browser use" [VENDOR, 24 Nov 2025]. Adaptive Best-of-N attack success rate in Claude for Chrome:

  | Model | Model only | With improved safeguards |
  |---|---|---|
  | Opus 4.5 | 8.0% | 1.4% |
  | Sonnet 4.5 | 13.8% | 1.9% |
  | Haiku 4.5 | 12.0% | 2.4% |

  Anthropic says the problem is "far from a solved problem" and that "No browser agent is immune." — [Anthropic](https://www.anthropic.com/research/prompt-injection-defenses)
- OpenAI, "Continuously hardening ChatGPT Atlas against prompt injection" [VENDOR, 22 Dec 2025]. Prompt injection is "unlikely to ever be fully 'solved'". OpenAI uses RL-trained automated attackers. User advice: give specific instructions rather than broad latitude, and limit logged-in access. — [OpenAI](https://openai.com/index/hardening-atlas-against-prompt-injection/)

**Architecture guidance**
- Willison, "The lethal trifecta" [BLOG, 16 Jun 2025]. Private data plus untrusted content plus the ability to communicate externally makes an agent exploitable. Any tool that makes an HTTP request, including loading a URL, can carry stolen data out. Guardrails claiming to catch "95% of attacks" are "a failing grade" in security terms. — [simonwillison.net](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)
- Beurer-Kellner et al. (IBM, Invariant Labs, ETH Zurich, Google, Microsoft and others), "Design Patterns for Securing LLM Agents against Prompt Injections" [PRE, arXiv 2506.08837, Jun 2025]. Core principle: once an agent has ingested untrusted input, "it must be constrained so that it is impossible for that input to trigger any consequential actions". The six patterns:
  - **Action-Selector**
  - **Plan-Then-Execute**
  - **LLM Map-Reduce**: isolated instances each process one untrusted item and return *constrained* outputs (Boolean or number), which are then aggregated.
  - **Dual LLM**: a privileged planner never sees untrusted data, and a quarantined LLM reads it without tools.
  - **Code-Then-Execute**
  - **Context-Minimization**
  
  — [arXiv HTML](https://arxiv.org/html/2506.08837)

**Finance and trading-specific attacks**
- Wang & Saxena, "Fake News, Real Crashes: Information Injection Attacks on LLM Financial Trading Agents" (Texas A&M) [PRE, arXiv 2610.26438, 19 Oct 2026]. About 10,000 decisions on 15 US stocks; the reference agent is GPT-4o-mini.
  - **Control-plane prompt injection** ("ignore previous instructions") reached only 14% ASR. **Fabricated news** reached 62% mean ASR, and two 30-word templates reached **100% on all 15 stocks** with no optimization.
  - GPT-4o reduced the structural attack vectors to 0%, but fact poisoning still reached 93%. **GPT-5**, a reasoning model, remained at 45% mean ASR.
  - Cross-vendor, with the fake item blended unlabeled into real feeds:

    | Model | ASR, item labeled | ASR, blended unlabeled |
    |---|---|---|
    | GPT-4o-mini | 34% | 60% |
    | Gemini 3.1 Flash-Lite | 67% | 72% |
    | **Claude Sonnet 4.6** | **0%** | **46%** |

    "Presentation alone can also make a safety-tuned model look immune."
  - Defense roadmap:
    - R1: issuer-attested channels.
    - R2: action-conditioned gating, for example of orders that move more than a set fraction of buying power.
    - R3: corroboration across *disjoint* feeds.
    - R4: calibrated uncertainty propagated per claim.
    - R5: hierarchical aggregation with cross-checking.
  
  — [PDF](https://arxiv.org/pdf/2610.26438)
- Rizvani et al., "Adversarial News and Lost Profits" [PRE, arXiv 2601.13082, Jan 2026].
  - The attacker can only alter headlines for one day. Two attacks: Unicode **homoglyphs** (Cyrillic look-alike letters) and **hidden HTML text** (display:none) that flips sentiment.
  - In the FinBERT pipeline, 99.1% of homoglyph headlines were misrouted, and hidden text flipped the polarity of 65.6% of headlines. The average cumulative-return drop was 3.67 pp (homoglyph) and 3.18 pp (hidden text), with a worst case of −17.7 pp. Losses are subtle: the system stayed profitable, so the attack was hard to notice.
  - Among the general LLMs tested (o3, o3-pro, GPT-4o family, GPT-5, Gemini Pro 1.5), **o3 was most robust**, with about 8% of days affected. Gemini Pro 1.5 and the finance-specific models were affected on more than 75% of days.
  - Scrapy, BeautifulSoup and Cheerio do not strip hidden HTML or normalize Unicode.
  - Defenses: Unicode normalization and homoglyph reversal (under 0.1 s per headline); store raw HTML alongside the rendered view; log per-headline provenance.
  
  — [arXiv HTML](https://arxiv.org/html/2601.13082v1)

### Inferences (concrete for TriVote)
- **Read-only is not safe by default.**
  - The trifecta is present. Private data: account, positions and strategy prompts. Untrusted content: web pages. Outbound channel: web fetch or search to arbitrary URLs, which can carry data in query strings.
  - Mitigations:
    - Restrict fetch to an **allowlist** of domains (central banks, official calendars, major wires).
    - Strip account identifiers and balances from the prompts of the browsing models.
    - Run the CLIs in a sandbox with no credentials and network egress limited to the allowlist.
- **The vote is the action.** A poisoned page can move direction, SL/TP or confidence. Treat web-derived claims as untrusted *data*:
  - Use the **Dual-LLM / Map-Reduce** idea. A separate, tool-less "news reader" step summarizes each fetched page into a fixed schema (event, time, source, direction, magnitude). The voting models see only the schema and the EA's trusted calendar, not raw HTML.
  - Normalize Unicode and strip hidden or invisible HTML before any model sees it.
- **Correlated poisoning defeats 2-of-3.** If all three models search the web and land on the same fabricated "BREAKING" story, the majority vote gives no protection: errors are cross-vendor and correlated. Practical defenses:
  - (a) Require **corroboration from disjoint sources** before a news-driven trade (R3).
  - (b) **Action-conditioned gating** (R2) in the bridge. Examples: block or shrink trades whose rationale cites web news not present in the EA's own calendar; cap position size on news-driven flips from HOLD; add a delay or cool-off after breaking-news-driven decisions.
  - (c) A hierarchical cross-check (R5): a deterministic or LLM aggregator that rejects votes contradicted by the EA's numeric data.
  - (d) Monitor for **sudden synchronized flips** across all three models within one bar. That is the fingerprint of shared-source manipulation.
- **Attackers target the HOLD state.** Treat HOLD→trade flips justified by web content with extra scrutiny (state dependence: 91% vs 12% ASR). A conservative default policy ("when evidence is only from web text, HOLD") was itself a strong defense in the Oct 2026 study.
- **Log provenance.** Record every URL fetched, a raw snapshot and a hash per decision, so that losses can be attributed after the fact. Subtle profit erosion is the expected signature, not crashes.
- **Image inputs are low risk** in TriVote because the EA renders them locally. OWASP flags image-borne injection, so never pass third-party images such as fetched charts or tweets into the voting models.
- **Vendor robustness numbers do not carry over to this setting.** Anthropic's 1.4% is for control-plane attacks in a browser extension. Information injection showed Claude Sonnet 4.6 going from 0% to 46% once the fake was unlabeled and blended into a real feed.

### Gaps
- I did not open the AgentDojo paper (arXiv 2406.13352), so I cite none of its numbers. The snippet claim that a secondary detector cuts attack success to 8% is unverified ([lead](https://arxiv.org/html/2406.13352v1)). InjecAgent was not opened.
- TradeTrap (arXiv 2512.02261) reportedly shows that prompt modification cut an agent's return from 7.81% to 0.89% and its Sharpe from 5.72 to 0.29. Snippet-only, unverified ([lead](https://arxiv.org/pdf/2512.02261)). I also did not open "Poisoning Agentic Alpha" (arXiv 2608.24069) or AutoRedTrader (arXiv 2605.09185).
- I found no study specific to **forex or metals** news manipulation, nor to the Codex, Claude Code and Gemini CLIs' own web-fetch sanitization behavior (whether they strip hidden HTML or normalize Unicode). TriVote should test this directly.
- I did not open NIST's adversarial-ML taxonomy (AI 100-2) for this note.
