# Scoring forecasters, combining experts online, and avoiding overfitting: applied to AI TriVote

How this was done: I read every source cited below myself, as a PDF converted to text or as an abstract page, unless a line says otherwise. Some equations in the Bailey/López de Prado PDFs did not survive text extraction. Where I give those formulas I say so, and they should be checked against the PDF. Lines marked **[SIM]** are my own Monte Carlo or closed-form calculations, not published results. Their assumptions are:
- Each trade is a binary SL/TP outcome. A win pays +b R and a loss pays −1 R. The win probability is set to give the stated true edge μ. With b = 1.5, a zero-edge trade wins 40% of the time and sd(R) = 1.22. With b = 3, it wins 25% and sd(R) = 1.73.
- Trades are independent, except in the overlap experiment.
- HOLD is modelled as: 30% of calls see a "clean move" and pay a penalty of −0.617, chosen so that always-HOLD averages −0.15; other calls earn +0.05; and every HOLD adds 0.25 × R of a lean trade.
- Traded calls carry a confidence factor of 0.9, because LLMs mostly state 80–100% confidence.

These are judgement-call assumptions. The real TriVote R distribution should replace them once logged data exists.

---

## Q1. Is "points = R × (0.5 + confidence/200)" incentive-compatible? What do proper and decision-theoretic scoring rules say?

### Takeaway
No. The expected score is E[R]·(0.5 + c/200), which is linear in confidence c. Whenever an AI believes its edge is positive, its best report is c = 100, whatever its true belief. This is the textbook improper "linear score" problem. Decision scoring theory says a proper score for a recommended action can reward only two things: picking the best action, and honestly stating that action's expected value. If confidence must stay in the score, it has to enter in a specific affine-in-R form with a quadratic "price" for stating it (given below). The cleaner design is to score a separate probability forecast with Brier or log score, and to score the trade itself by plain net R.

### Cited Findings
- A scoring rule is proper if the forecaster's expected score is optimised by reporting their true belief. Strictly proper rules include the logarithmic, spherical, pseudospherical and quadratic (Brier) scores. The Brier score comes from the convex function G(p) = Σ p_j² − 1 — [Gneiting & Raftery 2007, JASA](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf)
- "The linear score, LinS(p, ω) = p(ω), is not a proper scoring rule, despite its intuitive appeal… the linear score encourages overprediction at the modes of an assessor's true predictive density." Bernardo showed that every proper local scoring rule is equivalent to the log score — [Gneiting & Raftery 2007](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf)
- A scoring function is consistent for the mean if and only if it is a Bregman function; squared error is the canonical example. Scoring point forecasts with a function that does not match the target can "lead to grossly misguided inferences" — [Gneiting 2011, "Making and evaluating point forecasts"](https://arxiv.org/abs/0912.0902)
- Decision scoring rules cover the case where an expert recommends an action and gives a prediction, the principal takes that action, and only its outcome is observed. Such rules "can only incentivize the expert to reveal the expected utility of taking the recommended action." Other aspects of the outcome distribution cannot be strictly incentivised without damaging the incentive to recommend well — [Oesterheld & Conitzer, "Decision Scoring Rules"](https://www.andrew.cmu.edu/user/coesterh/DSRWINE.pdf). The file name suggests the WINE conference version; I did not verify the venue or year from the text.
- Their Theorem 1: a decision scoring rule s(μ̂, y), with μ̂ the reported expected utility and y the realised utility, is proper if and only if s(μ̂, y) = f(μ̂)(y − μ̂) + ∫₀^μ̂ f(x)dx + C for some non-negative, non-decreasing f. It is right-action proper if f > 0, and strictly proper with respect to the mean if and only if f is strictly increasing. The intuition is that the expert is paid in "shares" of the principal's outcome — [Oesterheld & Conitzer](https://www.andrew.cmu.edu/user/coesterh/DSRWINE.pdf)
- LLMs are highly overconfident when they state confidence in words. The values "predominantly fall within the 80% to 100% range and are typically in multiples of 5" — [Xiong et al., "Can LLMs Express Their Uncertainty?" arXiv 2306.13063](https://arxiv.org/abs/2306.13063)
- Under binary grading, abstaining is never optimal ("Observation 1"). The fix is to state an explicit confidence target in the prompt, for example: "Answer only if you are > t confident, since mistakes are penalized t/(1 − t) points…" Thresholds of t = 0.5, 0.75 and 0.9 give penalties of 1, 2 and 9 — [Kalai, Nachum, Vempala & Zhang 2025, "Why Language Models Hallucinate"](https://arxiv.org/abs/2509.04664)
- In open 3–8B models, writing the threshold into the prompt barely changed behaviour. Within an abstention format, raising t from 0.5 to 0.9 changed abstention by only −0.8 percentage points. The preprint also reports that in Kalai et al.'s own case study, four frontier models "all scored below always-abstain at 0.75 and 0.9." This is a single-author November 2026 preprint and has not been peer reviewed — [Moon 2026, arXiv 2611.14661](https://arxiv.org/abs/2611.14661)

### Inferences
- **The current rule is improper (derivation).** Write the multiplier as g(c) = 0.5 + c/200. The expected score is m·g(c), where m = E[R]. This is maximised at c = 100 when m > 0 and at c = 0 when m < 0. The stated confidence therefore carries no honest information about how large the edge is.
- In Oesterheld–Conitzer terms, R·g(c) is affine in R with slope g(c). For this to be proper, the intercept −g(c)·μ̂ + ∫g would have to be 0 for every report, which forces g to be constant. So "points = R" alone, which is f constant, is right-action proper. Multiplying by a free confidence factor is not.
- Practical effect: LLM confidence clusters at 80–100 (Xiong et al.), so g(c) is almost always 0.9–1.0. The factor adds little information. It mainly rewards AIs that state high confidence when they happen to have positive edge.
- **Proper repair if a confidence-weighted score is wanted (theorem-backed form, parameters are judgement).** Have the AI report μ̂, its expected net R for this trade, instead of a free confidence. Take f(x) = a + b·x with x clipped to x ≥ −a/b. Theorem 1 then gives **s(μ̂, R) = a·R + b·(μ̂·R − μ̂²/2)**. The expected score is a·m + b(μ̂·m − μ̂²/2), which is maximised exactly at μ̂ = m. Its optimal value a·m + b·m²/2 increases with m, so recommending the better trade is also optimal.
  - With a = 0.5 and b = 0.5: s = R·(0.5 + 0.5μ̂) − 0.25·μ̂². For μ̂ in [0, 1] the multiplier stays in the familiar 0.5–1.0 range, but overstating μ̂ now has a quadratic cost.
- **Simpler repair (recommended, judgement).**
  1. Score the trade by net R only, with no confidence multiplier.
  2. Separately elicit a probability on every call, including HOLD. For example p_up = P(+k ATR is hit before −k ATR within 16 bars), or a 3-way distribution over {up first, down first, neither}.
  3. Score that probability with a strictly proper rule: multi-class Brier Σ_j (p_j − o_j)², or log score with p clipped to [0.02, 0.98].
  4. Compute "confidence" for sizing from the AI's recalibrated probability and the SL/TP geometry: E[R] ≈ p·b − (1 − p) − cost.
- LLMs do not optimise TriVote points unless the scores are fed back into their prompts. Propriety still matters for **selection**, because weights, benching and lot sizes are driven by points. An improper score systematically favours over-stated confidence and gambling.

### Gaps
- I could not open the original JASA PDF of Gneiting & Raftery through DTIC (HTTP 403). The University of Washington copy above was used instead.
- I found no published study of proper decision scoring applied to LLM trading signals. The repair formula is my application of Theorem 1, not an established practice.

---

## Q2. How should calibration and discrimination be measured separately?

### Takeaway
Use a proper score (Brier or log) as the single headline number. Break it into reliability (calibration), resolution (discrimination) and uncertainty, and draw reliability diagrams. Calibration is necessary but not enough: the goal is "maximize sharpness subject to calibration." At TriVote's sample sizes, use few bins and report standard errors.

### Cited Findings
- The paradigm is "maximizing the sharpness of the predictive distributions subject to calibration." Calibration is a joint property of forecasts and outcomes. Sharpness is a property of the forecasts only. Proper scoring rules "address calibration and sharpness simultaneously" — [Gneiting, Balabdaoui & Raftery 2007, JRSSB](https://sites.stat.washington.edu/people/raftery/Research/PDF/Gneiting2007jrssb.pdf)
- Reliability diagrams plot accuracy against confidence. Expected Calibration Error (ECE) bins predictions into M equal-width bins: ECE = Σ_m (|B_m|/n)·|acc(B_m) − conf(B_m)|. Modern neural networks are often miscalibrated, and temperature scaling, a single-parameter post-hoc fix, is effective — [Guo et al. 2017, "On Calibration of Modern Neural Networks"](https://arxiv.org/abs/1706.04599)
- The expected Brier score splits into reliability, resolution and uncertainty. These components can be estimated from data, but the bias-corrected estimators have higher variance — [arXiv 1303.6182, "Variance estimation for Brier Score decomposition"](https://arxiv.org/abs/1303.6182) (abstract only)
- Stated LLM confidence is overconfident and clustered at 80–100% — [Xiong et al.](https://arxiv.org/abs/2306.13063)

### Inferences
- **Recommended per-AI dashboard (judgement).**
  - (a) Brier skill score against a climatology baseline (running base rates per symbol and session).
  - (b) Reliability diagram with 5 bins, or equal-count bins, until each AI has more than 500 resolved forecasts, plus ECE with a bootstrap confidence interval.
  - (c) Discrimination: Brier resolution term, and ROC-AUC of p_up for "up-first" outcomes.
  - (d) Sharpness: the spread of the AI's probabilities.
  - (e) Separately from all of these, mean net R of its traded calls, which is decision quality.
- Standard Murphy-form decomposition. This is the usual textbook form; I did not verify it against an opened source this session. Bin forecasts into K bins, with n_k forecasts, mean forecast f_k and outcome frequency ō_k in bin k, and overall base rate ō:
  - Brier = REL − RES + UNC
  - REL = Σ n_k/N·(f_k − ō_k)²
  - RES = Σ n_k/N·(ō_k − ō)²
  - UNC = ō(1 − ō)
- Recalibrate before use. Fit isotonic regression or a 2-parameter logistic (Platt-style) map from each AI's stated probability to observed frequency, using only past data in walk-forward fashion. Use the recalibrated probability in decisions and sizing. This is standard ML practice, the same family of fixes as Guo et al.'s temperature scaling. Here it is a judgement call.
- Do not use the current confidence factor as a calibration target. It is bounded at 0.5–1.0 and is not a probability of any defined event.

### Gaps
- I did not open Murphy (1973) itself; the AMS PDF returned 403.
- I found no source on how many forecasts are needed for a stable ECE at a given number of bins. The bin counts above are judgement.

---

## Q3. How should HOLD/abstention be scored without encouraging hiding or gambling?

### Takeaway
Decision theory (Chow's reject option, and Kalai et al.'s confidence targets) says abstention should earn a fixed, known amount. A trade should then be taken only when its expected value beats that amount. TriVote's "missed clean move" penalty, tuned so that always-HOLD averages −0.15 per call, means negative-edge trades out-score HOLD. That rewards gambling. The fix is in three parts:
- HOLD = 0, or a small fixed reward τ.
- A separate proper score on a probability forecast made on every call, so HOLD calls are still graded on information content.
- Sleeping-experts accounting with coverage reporting, so "hiding" is neither punished nor rewarded beyond what the evidence shows.

### Cited Findings
- Chow (1970) introduced the cost-based rejection model, with an explicit cost of rejecting. The cost-based, bounded-improvement and bounded-coverage reject models all lead to the same optimal strategy: a Bayes classifier with a randomized Bayes selection function — [Franc, Prusa & Voracek, "Optimal strategies for reject option classifiers" (JMLR / arXiv 2101.12523)](https://arxiv.org/abs/2101.12523)
- Selective prediction ("prediction with a reject option") aims "to reduce the error rate by abstaining from prediction when in doubt, while keeping coverage as high as possible." It is assessed with a risk–coverage trade-off. Example: 2% top-5 ImageNet error guaranteed with probability 99.9% at about 60% coverage — [Geifman & El-Yaniv 2017, arXiv 1705.08500](https://arxiv.org/abs/1705.08500)
- With binary grading, "abstaining is strictly sub-optimal." With an explicit threshold t (correct +1, wrong −t/(1−t), IDK 0), answering is optimal only when the probability of being correct exceeds t — [Kalai et al. 2025](https://arxiv.org/abs/2509.04664)
- Writing the threshold into the prompt does not make small open LLMs follow it. The author recommends reporting abstention rates, whether decisions respond to the threshold, and which items are answered — [Moon 2026 preprint](https://arxiv.org/abs/2611.14661)
- In the sleeping-experts (specialists) framework, each expert is either "awake" (predicting) or "asleep" (abstaining). Asleep specialists "suffer no loss." After each round, awake specialists' weights are updated multiplicatively and renormalised so their total weight is unchanged; asleep specialists are untouched — [Freund, Schapire, Singer & Warmuth 1997, "Using and combining predictors that specialize"](https://mwarmuth.bitbucket.io/pubs/C43.pdf)

### Inferences
- **Incentive arithmetic [SIM/closed form].** Against always-HOLD ≈ −0.15 per call, a trade at the lowest confidence scores 0.5·E[R]. It beats HOLD whenever E[R] > −0.30. At c = 100 it beats HOLD whenever E[R] > −0.15.
  - A coin-flip trader whose E[R] is slightly negative after spread (say −0.05) averages about −0.025 to −0.05 per call. That is above a perfect abstainer at −0.15.
  - So the current scheme ranks a skill-less over-trader above a correct holder, and pushes weights, benching and lot sizes in the wrong direction.
- The "clean 1.5 ATR move" penalty grades HOLD against a move that is only known after the fact and that the AI never forecast. It carries no proper-scoring justification. The "lean" term (0.25 × R) is effectively a free quarter-size trade, so HOLD is only partly an abstention.
- **Recommended HOLD scoring (judgement, grounded in Chow and Kalai).**
  1. **Decision score**: a HOLD scores 0, meaning no position. A trade scores R_net − τ, where τ is a required edge margin of about 0.03–0.05 R to cover estimation error and slippage not in the spread. The implied rule is to trade only if E[R_net] > τ.
  2. **Information score on every call**, HOLD included: a Brier or log score on the AI's 3-way probability (up-first, down-first, neither within 16 bars). An AI that holds because it correctly forecasts "neither" earns information credit. An AI that holds while hiding real directional knowledge loses resolution credit.
  3. **Lean**: remove it. The probability forecast already carries the AI's directional lean, so it no longer needs a separate quarter-size trade.
- **Hiding.** With sleeping-experts accounting, an AI is judged only on the rounds it traded (decision score) and on all rounds (information score). Shrinkage (Q4/Q5) uses its count of awake rounds, so an AI that rarely trades stays near the prior weight instead of being rewarded for a short lucky streak. Also report each AI's **coverage** (fraction of calls that are BUY/SELL) and its risk–coverage curve, as Geifman & El-Yaniv and Moon suggest.
- **Gambling.** Gambling is removed because negative-EV trades now score below HOLD's 0. It is further dampened because the confidence multiplier is gone (Q1).
- Confidence thresholds in prompts should not be relied on to make LLMs abstain properly (Moon 2026). Let the system apply the threshold to recalibrated probabilities instead of asking the LLM to apply it.

### Gaps
- I found no paper that specifically designs abstention scoring for trading-signal LLMs.
- I found no peer-reviewed evidence on whether frontier LLMs, as opposed to the 3–8B open models in Moon 2026, follow stated trading-style thresholds.

---

## Q4. Online expert aggregation (Hedge / multiplicative weights, fixed share, sleeping experts, Thompson sampling, BMA): how do they compare with the current "clamp(1 + Σlast40/(n+10), 0.25, 2)"?

### Takeaway
With only three experts and noisy per-call gains, the decisive facts are:
- Worst-case regret bounds are small in absolute terms but comparable to the edges that matter.
- Equal weights are notoriously hard to beat (the forecast-combination puzzle).
- The current weight is mostly noise.

A principled replacement is **exponential weights over awake rounds** (sleeping experts) with **fixed share**, so weights never die and can recover after regime change, and with a horizon-tuned learning rate. The alternative is a Bayesian shrinkage weight with a much stronger prior than the current "+10". Thompson sampling suits strategy selection and exploration better than AI weighting.

### Cited Findings
- **Hedge / exponentially weighted forecaster (EWA)**, Theorem 2.2: for convex losses in [0, 1], regret ≤ ln N/η + nη/8. With η = √(8 ln N / n) this becomes √((n/2) ln N). Exponentially weighted forecasters were introduced by Littlestone & Warmuth (the weighted majority algorithm) and Vovk (the aggregating algorithm) — [Cesa-Bianchi & Lugosi, *Prediction, Learning, and Games*, ch. 2](https://ece.iisc.ac.in/~aditya/Prediction_Learning_and_Games.pdf). This copy's authorisation is unverified; the book is Cambridge University Press 2006.
- For tuning that holds at every time step without knowing the horizon, the book's Theorem 2.3 uses a time-varying η_t = √(8 ln N / t). Chernov gives an improved constant with η_t = √(4 ln N / t) — [Chernov, arXiv 1011.5668](https://arxiv.org/abs/1011.5668)
- **Fixed share**:
  - Update: w_i,t = α·W_t/N + (1 − α)·v_i,t, where v_i,t = w_i,t−1·e^(−η·loss). "With α = 0 the fixed share forecaster reduces to the simple exponentially weighted average forecaster… A positive value of α forces the weights to stay above a minimal level."
  - Tracking-regret bound (Theorem 5.2): ((m + 1)/η)·ln N + (1/η)·ln(1/((α/N)^m·(1 − α)^(n−m−1))) + nη/8, for any sequence with m switches.
  - Good tuning (Corollary 5.1): α = m/(n − 1).
  - Fixed share was introduced by Herbster & Warmuth.
  — [Cesa-Bianchi & Lugosi ch. 5.2](https://ece.iisc.ac.in/~aditya/Prediction_Learning_and_Games.pdf)
- Mirror descent with an entropic regulariser and the fixed-share update p_j,t+1 = α/d + (1 − α)·v_j,t+1 give essentially the same bounds on a generalised regret. That regret covers shifting, adaptive and discounted regret, with adaptive tuning possible — [Cesa-Bianchi, Gaillard, Lugosi & Stoltz 2012, "Mirror Descent Meets Fixed Share"](https://arxiv.org/abs/1202.3323)
- **Sleeping experts / time-selection functions.** For N actions, M time-selection functions and K modification rules, regret is O(√(T·N·log(MK))). (The square root was garbled in text extraction; check the PDF.) Each sleeping expert becomes an ⟨expert, time-selection⟩ pair, guaranteeing that "our loss during the time that expert was awake is not much more than its loss in that period." Real-valued selection functions give "a confidence-weighted notion of regret" — [Blum & Mansour 2007, JMLR, "From External to Internal Regret"](http://home.ttic.edu/~avrim/Papers/regret.pdf)
- Specialists that abstain are handled by renormalising over awake experts only — [Freund, Schapire, Singer & Warmuth 1997](https://mwarmuth.bitbucket.io/pubs/C43.pdf). The book models specialists through "activation functions" — [Cesa-Bianchi & Lugosi §4](https://ece.iisc.ac.in/~aditya/Prediction_Learning_and_Games.pdf)
- **Bayesian model averaging connection.** Under log loss, the mixture forecaster's normalised weights equal posterior probabilities. It "is sometimes called bayesian mixture or bayesian model averaging," with regret ≤ ln(1/π_i) against expert i, where π_i is the prior weight. The book also covers discounted regret (§2.11), which down-weights old losses — [Cesa-Bianchi & Lugosi](https://ece.iisc.ac.in/~aditya/Prediction_Learning_and_Games.pdf)
- **Forecast-combination puzzle.** "The simple average with equal weights often outperforms more complicated weighting schemes." Smith & Wallis (2009) attribute this to finite-sample error in estimating the weights — [Wang, Hyndman, Li & Kang, "Forecast combinations: an over 50-year review" (arXiv 2205.04216)](https://arxiv.org/abs/2205.04216)
- **Thompson sampling**:
  - Highly competitive empirically. In simulations its regret is lower than UCB's.
  - More robust than UCB when feedback is delayed or batched, because it randomises.
  - Reshaping the posterior with α < 1 reduces exploration and often lowers average regret, at the cost of higher variance.
  - A batch-updated regularised logistic regression version handles the contextual case.
  — [Chapelle & Li 2011, NIPS](https://proceedings.nips.cc/paper_files/paper/2011/file/e53a0a2978c28872a4505bdb51db06dc-Paper.pdf)
- **Discounted Thompson sampling** for non-stationary bandits updates S ← γS + r and F ← γF + (1 − r) for the pulled arm, and decays the other arms' S and F by γ — [Raj & Kalyani 2017, arXiv 1707.09727](https://arxiv.org/abs/1707.09727). A search snippet of later work said the original paper gave no regret upper bound; I did not open that follow-up, so this is unverified.

### Inferences
- **The current weight is mostly noise [SIM].** For an AI with n = 40, with zero, +0.1 R or +0.2 R true edge, the weight 1 + Σ/(n + 10) averages about 0.94, 0.98 and 1.02, each with sd ≈ 0.11.
  - A zero-skill AI outweighs a +0.2 R AI in 29% of 40-call windows.
  - The clamp at [0.25, 2.0] almost never binds. The weight mainly reflects the last 40 calls' luck.
- The "+10" is an implicit Gaussian prior, k = σ²/τ². Per-call sd σ ≈ 0.85–1.2 points (my simulations: 0.84–0.87 for the mixed HOLD/trade model; 1.2–1.7 for trades only). k = 10 then implies a prior sd of true edge τ ≈ 0.3–0.4 per call, a belief that edges of ±0.3 R per call are common. A more realistic prior of τ ≈ 0.1 R implies **k ≈ 100–150**. That is about ten times more shrinkage than now (judgement on τ).
- **Worst-case theory sets the scale.** Rescale gains to [0, 1] by (x + 1)/4, with x clipped to [−1, +3] R. For N = 3 and n = 1000 calls, η = √(8 ln 3 / 1000) ≈ 0.094 per rescaled unit, which is about 0.023 per R point. The regret bound is √(500·ln 3) ≈ 23.4 rescaled units, or about 94 R in total, ≈ 0.09 R per call. That is the same size as the edges being chased. Regret guarantees therefore do not show that adaptive weighting will beat equal weights here, which fits the combination puzzle.
- **Recommended AI weighting (judgement, theory-backed form).** Sleeping-experts Hedge with fixed share, over awake rounds.
  - Awake set A_t = AIs that issued BUY/SELL, or all AIs if probability forecasts are scored on every call.
  - Gain g_i,t = clip(score_i,t, −1, 3) rescaled to [0, 1].
  - Update v_i ← w_i·exp(η·g_i,t) for i in A_t, then renormalise so Σ_{i∈A_t} v_i = Σ_{i∈A_t} w_i.
  - Then w ← α/3 + (1 − α)·v/Σv.
  - Parameters: η ≈ 0.05–0.1 in rescaled units, which is ≈ 0.4–1.0 of the horizon-optimal √(8 ln 3/n) (0.133 at n = 500, 0.094 at n = 1000). Lean low, because the losses are stochastic rather than adversarial. α ≈ m/(n − 1). If you expect about 2 meaningful regime changes per 1,000 graded calls, α ≈ 0.002; use a floor of α ≥ 0.01 if faster recovery is wanted. The fixed-share floor replaces hard benching.
  - Score updates arrive with up to 16 bars of delay. Apply each update when the outcome resolves.
- **Alternative: Bayesian shrinkage weight (judgement).**
  - μ̂_i = Σx/(n_eff,i + k), with k = σ_i²/τ², τ ≈ 0.1 and σ_i estimated per AI.
  - Weight w_i ∝ exp(λ·μ̂_i/SE_i), or simply P(μ_i > 0 | data) = Φ(μ̂_i/SE_i), normalised.
  - Use n_eff from Q6, not the raw count.
- **Log-loss BMA** over the three AIs' probability forecasts (η = 1 with log loss) is the coherent Bayesian choice. Pure BMA tends to concentrate on one model, so mix it with fixed share or discounting (book §2.11 and §5.2). That tendency is a common observation, not something I verified in a source.
- **Thompson sampling** fits the **strategy library** better than AI weights. Each probation strategy is an arm, and TS allocates small-size exploration trades. Use discounted TS with γ ≈ 0.99, a memory of about 100 trades (judgement). Use Beta posteriors on "TP before SL", or Gaussian posteriors on R. TS's robustness to delayed and batched feedback (Chapelle & Li) suits the 16-bar resolution lag.
- Weights matter less than they look. With three voters and a "≥ 2 agreeing active AIs" rule, weights only change the outcome in some 2-vs-1 splits. Their main effect is on lot sizing (Q7). Removing weight noise from sizing matters more than optimising the vote. This depends on how TriVote counts HOLD votes, which I could not inspect.

### Gaps
- I opened Herbster & Warmuth (1998) and Freund & Schapire (1997, Hedge) only through the book's attributions and third-party PDFs, not the original journal versions.
- I found no empirical study of Hedge or fixed share used to weight LLM trading agents.

---

## Q5. How many trades are needed to tell skill from luck? MinTRL, deflated Sharpe, PBO, multiple testing, applied to promoting/retiring after 8 or 20 trades and benching after 20 calls

### Takeaway
Per-trade R has sd ≈ 1.2–1.7. Even a good edge of +0.1 R needs about 400 independent trades for one-sided 95% confidence that it is positive. +0.2 R needs about 100, and +0.3 R about 50. Decisions after 8 or 20 trades are close to coin flips. With a library of many strategies, multiple testing makes false promotions almost certain. The current active-retirement rule (rolling last-20 average R < −0.15) is a repeated test, and it retires even genuinely good strategies with near certainty within about 200 trades.

### Cited Findings
- **Minimum Track Record Length (MinTRL).** This is the track-record length needed to reject "SR ≤ SR*" at a given confidence. It grows when the estimated SR is smaller, skew is more negative, tails are fatter, or the required confidence is higher. It "is expressed in terms of number of observations." The asymptotics assume a CLT, which "is typically assumed to hold for samples in excess of 30 observations" — [Bailey & López de Prado, "The Sharpe Ratio Efficient Frontier," Journal of Risk](https://www.davidhbailey.com/dhbpapers/sharpe-frontier.pdf)
  - The published formula, reproduced from the paper's known form because the PDF equations did not extract (verify against the PDF): **MinTRL = 1 + [1 − γ₃·SR + ((γ₄ − 1)/4)·SR²]·(z_α/(SR − SR*))²**, where γ₃ is skewness and γ₄ is (non-excess) kurtosis.
- Under IID returns, a 95% confidence interval for SR is SR ± 1.96·√((1 + SR²/2)/T). Serial correlation can overstate an annualised Sharpe ratio "by as much as 65 percent" — [Lo 2002, "The Statistics of Sharpe Ratios," FAJ](https://traders.studentorg.berkeley.edu/papers/The-Statistics-of-Sharpe-Ratios.pdf)
- **Deflated Sharpe Ratio (DSR)** corrects for "selection bias under multiple testing and non-Normally distributed returns."
  - After N independent trials, the expected maximum SR under the null is approximately √V[{SR_n}]·((1 − γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e))), where γ ≈ 0.5772 is the Euler–Mascheroni constant. The structure was verified in the text; the symbols were garbled.
  - DSR is a PSR whose threshold is this expected maximum.
  - An appendix shows how to determine N when trials are not independent.
  — [Bailey & López de Prado 2014, "The Deflated Sharpe Ratio," JPM](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)
- **Probability of Backtest Overfitting (PBO)** via combinatorially symmetric cross-validation (CSCV):
  1. Split the T × N performance matrix into an even number S of row blocks.
  2. Form every combination of S/2 blocks as the in-sample set, with the complement as out-of-sample. For S = 16 the paper prints "12,780" combinations; C(16,8) is actually 12,870.
  3. In each combination, pick the in-sample best strategy and compute the logit of its out-of-sample relative rank.
  4. PBO = the probability that "the model configuration selected as optimal IS will underperform the median of the N model configurations OOS."
  The paper notes that standard hold-out "tend[s] to be unreliable and inaccurate in the context of investment backtests" — [Bailey, Borwein, López de Prado & Zhu, "The Probability of Backtest Overfitting"](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf)
- **Multiple testing in finance.** Harvey, Liu & Zhu catalogue 316 factors and argue that a t-ratio of 2.0 "does not make any economic or statistical sense"; "a newly discovered factor needs to clear a much higher hurdle, with a t-ratio greater than 3.0," and "most claimed research findings in financial economics are likely false."
  - Bonferroni: p_i^adj = min(M·p_i, 1). It controls the family-wise error rate (FWER) under any dependence.
  - Holm (step-down, FWER): reject H(1)…H(k−1), where k is the smallest index with p(k) > α/(M + 1 − k).
  - BHY controls the false discovery rate (FDR) under arbitrary dependence.
  — [Harvey, Liu & Zhu, NBER w20592 / RFS 2016](https://www.nber.org/papers/w20592)
- It can take a very long time to tell close strategies apart. For a 1.0% versus a 1.1% edge in coin tossing, "it takes two million trials to have an 84% chance that game A dominates game B" — [MacLean, Thorp & Ziemba, "Good and bad properties of the Kelly criterion"](https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf)

### Inferences
- **Trades needed [SIM/closed form, independent trades].** n = ((z_α + z_β)·σ/μ)², with σ = 1.2:

  | True edge μ | Point estimate at t = 2 | 5% one-sided, 80% power | t = 3 hurdle (HLZ), 80% power |
  |---|---|---|---|
  | 0.05 R | 2,304 | 3,563 | 8,502 |
  | 0.1 R | 576 | 891 | 2,126 |
  | 0.2 R | 144 | 223 | 531 |
  | 0.3 R | 64 | 99 | 236 |

  - With σ = 1.7 (TP/SL ≈ 3), multiply each figure by about 2.
  - MinTRL (SR* = 0, b = 1.5 binary outcomes) at 95%: about 410 trades for μ = 0.1, 105 for μ = 0.2 and 49 for μ = 0.3. At 99%: 818, 209 and 97.
- **Promotion after 8 trades with average R > +0.05 [SIM, b = 1.5].**

  | True edge | P(promote) | P(retire) |
  |---|---|---|
  | −0.1 R | 0.32 | 0.40 |
  | 0 R | 0.40 | 0.32 |
  | +0.1 R | 0.50 | 0.24 |
  | +0.3 R | 0.68 | 0.12 |

  - With b = 3, a zero-edge strategy is promoted 32% of the time, and +0.1 R only 39%.
  - With 10 zero-edge candidates, the chance that at least one is promoted is 0.99, and about 4 are promoted on average. With 20 candidates, about 8.
  - The DSR expected-maximum formula says the best of 20 zero-edge strategies after 8 trades each shows an average of about +0.8 R. After 50 trades each it is still about +0.33 R.
- **Active retirement (rolling last-20 average R < −0.15, checked every trade) [SIM].** Probability of being retired within 200 trades:
  - b = 1.5: 1.00 at zero edge, 0.99 at +0.1 R, 0.92 at +0.2 R, 0.77 at +0.3 R.
  - b = 3: about 1.00 for all of these.
  - The rule is a repeated significance test with no multiplicity control. It retires everything eventually, so the library churns and survivorship looks like "rotation".
- **Benching (after 20+ calls, rolling average < −0.3) [SIM, mixed HOLD/trade model].** Probability of being benched at least once within 500 calls:
  - 20-call window: 1.00 at zero edge, 1.00 at +0.1 R, 0.98 at +0.2 R.
  - 40-call window: 0.88, 0.65 and 0.37.
  - Part of this comes from the HOLD penalty dragging honest holders down (Q3).
- **Recommended promotion rule (judgement; error rates from [SIM]).**
  - Gaussian posterior with a skeptical prior μ ~ N(0, τ²), τ = 0.1 R, so k = σ²/τ² ≈ 150.
  - Promote when P(μ > 0 | data) ≥ 0.9 and n_eff ≥ 30. Retire from probation when P(μ < 0 | data) ≥ 0.9.
  - Checked after every trade for up to 300 trades: a zero-edge strategy is promoted first 17% of the time (versus 40% now). +0.2 R is promoted first 94% of the time, with a median of about 104 trades. −0.1 R is promoted only 2% of the time.
  - Use 0.95 to cut false promotions further.
  - If the library has K live candidates, either apply BHY at FDR 10% across candidates' t-statistics on n_eff, or require t ≥ 3 (HLZ). Track K over all strategies ever tried, which is the N that DSR needs.
- **Recommended retirement rule (judgement).** Use change detection (CUSUM, Q8), not a rolling-window threshold. Also periodically run CSCV/PBO over the whole library's per-strategy trade logs to estimate how much the "promoted" set is overfit.
- **Recommended AI benching (judgement).**
  - Replace hard benching with the fixed-share weight floor (Q4).
  - If a hard bench is kept for cost or safety, bench only when P(μ_i < −0.05 | data) ≥ 0.95 with n_eff ≥ 100.
  - Keep grading benched AIs in shadow mode (sleeping experts allows this), and reinstate them on the symmetric criterion.

### Gaps
- PDF text extraction garbled the MinTRL and DSR equations. I reproduced them from the papers' known published form, and they should be checked against the PDFs.
- I did not open the published RFS version of HLZ or the original Benjamini–Hochberg/Yekutieli papers; the BHY details come from HLZ.
- I found no source that sets thresholds for strategy libraries tagged by LLMs specifically.

---

## Q6. Overlapping and correlated observations: calls every 15 minutes with 4-hour horizons, correlated FX pairs

### Takeaway
Consecutive same-direction calls on one symbol share most of their price path, so their outcomes are strongly autocorrelated. In my simulation the variance inflation was about 5–7, giving an effective sample size of about n/6. Calls on correlated pairs at the same moment are close to duplicates. Every sample-size rule above must use n_eff, not the raw count. The ways to do this are de-duplication into episodes, HAC or cluster-robust standard errors, or a block bootstrap with blocks at least one horizon long.

### Cited Findings
- Overlapping observations induce autocorrelation in errors. In Britten-Jones et al.'s ten-year-horizon example, Newey-West or Hansen-Hodrick estimates gave "severe underestimates of the standard error, with corresponding over-estimates of the t-statistics." Their fix aggregates regressors so the dependent variable is non-overlapping, after which conventional OLS, White or Newey-West inference is asymptotically valid and performs better in finite samples — [Britten-Jones, Neuberger & Nolte 2011, JBFA](https://openaccess.city.ac.uk/id/eprint/15212/1/JBFA%20Overlapping%20observations%20with%20BrittenJones.pdf)
- With serial correlation, the variance of a q-period return is qσ² + 2σ²·Σ_{k=1}^{q−1}(q − k)ρ_k. The Sharpe-ratio scaling factor is therefore η(q) = q/√(q + 2·Σ(q − k)ρ_k), not √q — [Lo 2002](https://traders.studentorg.berkeley.edu/papers/The-Statistics-of-Sharpe-Ratios.pdf)
- Block bootstraps for dependent data include the circular/moving-blocks bootstrap and the stationary bootstrap (random geometric block lengths, Politis & Romano). The optimal expected block size grows as N^(1/3), with an automatic estimator — [Politis & White 2004, "Automatic Block-Length Selection for the Dependent Bootstrap," Econometric Reviews](https://bashtage.github.io/kevinsheppard.com/files/teaching/mfe/advanced-econometrics/Politiswhite.pdf)
- DSR needs the number of *independent* trials, and its appendix shows how to adjust N when trials are correlated — [Bailey & López de Prado 2014](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)

### Inferences
- **[SIM]** Setup: BUY on every M15 bar, SL 1.5 units, TP 2.25 units, 16-bar cap, driftless random walk.
  - Outcome autocorrelation: lag 1 = 0.61, lag 2 = 0.46, lag 4 = 0.27, lag 8 = 0.11, near 0 by lag 12–16.
  - Variance inflation 1 + 2Σρ_k ≈ 6.6. Checking with block means: about 4.8 for 16-bar blocks, 6.0 for 32-bar blocks, 6.7 for 64-bar blocks.
  - So 100 such calls carry roughly the information of 15–20 independent trades. For example, "8 trades" for a strategy may be about 1–3 independent observations.
- **Recommended handling (judgement, in order of simplicity).**
  1. **Episode de-duplication.** Within each (symbol, direction) pair, merge calls whose entry falls inside an open trade's 16-bar window into one "episode". Score the episode once, either as the first trade's R or as the average R of its member trades, and count it as n = 1. Keep the per-call grading for weights, but use episode counts in every n in Q5.
  2. **Cross-pair clustering.** Treat calls on highly correlated instruments within the same 16-bar window as one cluster. Examples are EURUSD/GBPUSD/USDCHF (as USD legs), XAUUSD/XAGUSD, and the JPY crosses. Compute cluster-robust standard errors, or count each cluster as about 1 + (m − 1)(1 − ρ̄) effective observations (a judgement approximation).
  3. **Stationary/block bootstrap** of per-trade R ordered in time. Set the block length to the larger of 16 bars and the Politis–White automatic estimate, and resample whole days to keep cross-pair dependence.
  4. For SE of mean R in reports, use Newey-West with a lag of at least 16 calls per symbol. Britten-Jones et al. show that Newey-West and Hansen-Hodrick can still understate SE in small samples, so prefer (1) or (3).
- The "drought mode" counter and any rolling window should also count episodes, not raw M15 decisions.

### Gaps
- I found no published estimate of LLM-call outcome autocorrelation. The variance inflation of 5–7 comes from a driftless random-walk simulation, and real FX with momentum or mean reversion and LLM herding could be higher or lower.
- I did not open Newey & West (1987), Hansen & Hodrick (1980) or Politis & Romano (1994) themselves.

---

## Q7. Position sizing tied to estimated edge: fractional Kelly with estimation error. Is scaling lots 0.5–1.5× by recent points sound?

### Takeaway
Kelly sizing is the edge divided by the odds. It is extremely sensitive to errors in the estimated mean, and over-betting is far more costly than under-betting: betting twice Kelly gives roughly zero growth. With edges estimated from tens of trades, the standard error is larger than the edge itself. Scaling lots up by recent points or by an 8-trade strategy average R amounts to sizing on noise. Use small fixed fractional risk, shrink any edge-based multiplier hard, prefer downward-only adjustments, and de-risk on drawdown.

### Cited Findings
- Kelly maximises long-run growth, but its wagers can be very large, "hence, the Kelly criterion can be very risky in the short term." For a two-outcome bet, "the optimal Kelly wager is the edge (expected return) divided by the odds." Errors in means versus variances and covariances are about 20:2:1 in importance — [MacLean, Thorp & Ziemba](https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf)
- For processes well approximated by continuous time, growth falls to zero plus the risk-free rate "when one bets exactly twice the Kelly wager." Beyond Kelly, risk rises and growth falls. Investors "should bet Kelly or less" — [MacLean, Thorp & Ziemba](https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf)
- Blackjack example (2% edge). The table text is partly garbled, but the row values are readable:

  | Kelly fraction | P(double before halving) | Relative growth |
  |---|---|---|
  | 0.1 | 0.999 | 0.19 |
  | 0.2 | 0.998 | 0.36 |
  | 0.3 | 0.98 | 0.51 |
  | 0.4 | 0.94 | 0.64 |
  | 0.5 | 0.89 | 0.75 |

  Also: "practitioners who wish to protect capital above all, sharply reduce risk as their drawdown increases" — [MacLean, Thorp & Ziemba](https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf)
- "The Kelly betting criterion ignores uncertainty in the probability of winning the bet and uses an estimated probability." Shrinking bets in proportion to parameter uncertainty improves out-of-sample results, in simulation and on tennis-betting data, and a simple "back of envelope" shrinkage correction is given — [Baker & McHale 2013, Decision Analysis (abstract via IDEAS)](https://ideas.repec.org/a/inm/ordeca/v10y2013i3p189-199.html)

### Inferences
- **[closed form]** Take b = 1.5 and a true μ = +0.1 R (win rate 44%). Kelly then risks f* = μ/b ≈ 6.7% of equity per trade, already far above typical retail risk limits.
  - SE(μ̂) ≈ 1.22/√n. At n = 20, 50 and 100 independent trades, the chance that μ̂ ≥ 2μ (meaning you would bet at least twice Kelly) is 0.36, 0.28 and 0.21. The chance that μ̂ < 0 is the same.
  - Even at n = 400 both are about 0.05.
  - Overlap (Q6) makes this several times worse.
- **The current lot scaling is unsound as designed.**
  - The weights are about 1 ± 0.11 noise (Q4). Strategy average R after 8 trades has SE ≈ 0.43 R.
  - So the 0.5–1.5× multiplier is close to a random multiplier, and it rises after lucky streaks (hot-hand sizing).
  - It adds variance with no demonstrated expected benefit, and it raises the chance of over-betting during a regime turn.
- **Recommended sizing (judgement).**
  1. Base risk fixed at 0.25–0.5% of equity per *episode*, not per call, so overlapping same-direction calls do not stack.
  2. Optional edge multiplier m = clip(μ_post/μ_ref, 0.5, 1.0). Here μ_post is the shrunk posterior mean (τ = 0.1 R prior, n_eff), and μ_ref ≈ 0.1–0.15 R. Allow sizes above 1.0, up to 1.25, only once P(μ > 0) ≥ 0.95 with n_eff ≥ 200.
  3. If a Kelly framing is wanted, use at most 1/4–1/2 Kelly on the *posterior* edge, which follows Baker–McHale-style shrinkage.
  4. De-risk on drawdown: for example, cut base risk by half after a 5–8% peak-to-trough fall, following the practitioner observation in MacLean, Thorp & Ziemba. The thresholds are judgement.
  5. Correlated exposure cap: sum risk across correlated pairs (USD legs, metals) under a single cap.
- **Drought mode** (half size after 48 no-trade decisions). If drought mode lowers the bar for trading, it trades lower-quality signals because time has passed, not because evidence has changed. Selective-prediction theory picks the threshold from the risk–coverage curve, not from elapsed time. Recommendation: remove it, or turn it into an explicitly budgeted exploration slice at 0.1–0.25× size. Track its trades separately and keep them out of AI and strategy scores (judgement).

### Gaps
- I read only the Baker & McHale abstract, not their exact shrinkage formula.
- I found no published Kelly-with-estimation-error results calibrated to FX intraday R-multiple distributions.

---

## Q8. Regime change and concept drift: discounting, CUSUM, Page-Hinkley, ADWIN for detecting when an AI or strategy stops working

### Takeaway
Rolling-window thresholds checked on every trade act as repeated tests with uncontrolled false alarms. Sequential change detectors are designed to trade false-alarm rate against detection delay explicitly. Combine soft forgetting in the weights (fixed share or discounting, Q4) with a CUSUM- or ADWIN-type alarm for hard actions such as retirement and benching.

### Cited Findings
- CUSUM (Page 1954): g_t = max(0, g_{t−1} + (x_t − δ)), with an alarm when g_t > λ. Lower δ gives faster detection at the cost of more false alarms.
- Page-Hinkley: m_T = Σ_t (x_t − x̄_T − δ), M_T = min_t m_t, with an alarm when m_T − M_T > λ.
- Both formulas come from [Pesaranghader et al., arXiv 1709.02457](https://arxiv.org/abs/1709.02457), summarising Gama et al. 2014 (ACM Computing Surveys 46(4)). I could not open the survey's own text (core.ac.uk returned 403).
- **ADWIN.** The window grows automatically while data are stationary and shrinks on change, with "rigorous guarantees… as bounds on the rates of false positives and false negatives." The test compares sub-window means against ε_cut = √((1/(2m))·ln(4/δ′)), with δ′ = δ/n and m the harmonic mean of the two sub-window sizes. If the mean is constant, the probability of shrinking the window at any step is at most δ — [Bifet & Gavaldà, "Learning from Time-Changing Data with Adaptive Windowing"](https://www.cs.upc.edu/~gavalda/papers/adwin06.pdf)
- Discounted regret, fixed share and adaptive regret give forgetting with guarantees — [Cesa-Bianchi & Lugosi §2.11, §5.2](https://ece.iisc.ac.in/~aditya/Prediction_Learning_and_Games.pdf); [Cesa-Bianchi et al. 2012](https://arxiv.org/abs/1202.3323). Discounted Thompson sampling covers the bandit case — [Raj & Kalyani](https://arxiv.org/abs/1707.09727)

### Inferences
- **[SIM]** CUSUM for retirement: input x = net R per independent trade, reference k = 0 (the midpoint between "working" +0.1 R and "broken" −0.1 R), g_t = max(0, g_{t−1} − x_t), alarm when g > h. With b = 1.5 (σ ≈ 1.22):

  | Threshold h | Median run, +0.1 R | Median run, 0 R | Median run, −0.1 R | Median run, −0.2 R | P(alarm ≤ 200), +0.1 R | P(alarm ≤ 200), 0 R | P(alarm ≤ 200), −0.2 R |
  |---|---|---|---|---|---|---|---|
  | 20 | 729 | 230 | 118 | 76 | 0.14 | 0.43 | 0.98 |
  | 30 | over 1,500 | 501 | 203 | 129 | 0.02 | 0.14 | 0.85 |
  | 40 | over 1,500 | 862 | 302 | 176 | 0.00 | 0.03 | 0.63 |

  "Over 1,500" means the median run reached the simulation cap of 1,500 trades.

  Compare the current rolling rule, which retires a +0.1 R strategy within 200 trades with probability 0.99.
- **Recommendation (judgement): h ≈ 25σ_R**, about 30 for b = 1.5 and about 43 for b = 3, applied to episodes rather than raw calls. Also run a second CUSUM on the AI's *information score* (Brier skill) to catch calibration decay before P&L shows it.
- ADWIN with δ ≈ 0.01 on clipped, [0, 1]-rescaled per-episode scores is a parameter-light alternative. It suits AI weights, because it also yields an automatically sized "recent" window to replace the fixed last-40.
- Detecting a 0.2 R drop needs on the order of 100+ independent trades whatever the method. Small, slow-trading strategies cannot be monitored reliably, so retire them on prior grounds (no evidence after N_max trades), not on noise.
- Use soft forgetting for weights (fixed share α ≈ 0.002–0.01, or exponential discount γ ≈ 0.99–0.995 per graded call, a memory of about 100–200). Use hard alarms only for structural actions.

### Gaps
- I found no study of drift detectors on LLM trading-signal streams. All parameters above are simulation-derived judgement.
- CUSUM/PH optimality theory (Lorden, Moustakides) was not opened.

---

## Q9. Mechanism-by-mechanism critique of AI TriVote and better-founded alternatives (synthesis)

### Takeaway
Most of TriVote's mechanisms have the right intent: shrinkage, benching, promotion and retirement, sizing by conviction. But almost all of them act on samples one to two orders of magnitude too small, ignore overlap, and use an improper score. The biggest gains are expected from four changes:
1. A proper scoring design: net R for decisions plus Brier/log for probabilities, with HOLD = 0.
2. Effective-sample-size accounting.
3. Shrinkage or posterior rules with skeptical priors, plus CUSUM-type alarms, in place of fixed small-n thresholds.
4. Fixed-fraction sizing that does not scale up on recent luck.

### Cited Findings
- Improper linear scores encourage over-statement — [Gneiting & Raftery 2007](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf). Proper decision scores must be affine in the realised outcome — [Oesterheld & Conitzer](https://www.andrew.cmu.edu/user/coesterh/DSRWINE.pdf)
- Binary grading penalises abstention, and explicit thresholds fix the incentive — [Kalai et al. 2025](https://arxiv.org/abs/2509.04664). Small LLMs do not reliably follow such thresholds — [Moon 2026](https://arxiv.org/abs/2611.14661)
- Equal weights are hard to beat — [Wang et al. review](https://arxiv.org/abs/2205.04216). Fixed share and sleeping experts give tracking and abstention guarantees — [Cesa-Bianchi & Lugosi](https://ece.iisc.ac.in/~aditya/Prediction_Learning_and_Games.pdf); [Freund et al. 1997](https://mwarmuth.bitbucket.io/pubs/C43.pdf)
- Hurdles and multiplicity — [HLZ](https://www.nber.org/papers/w20592); [DSR](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf); [PBO](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf); [MinTRL](https://www.davidhbailey.com/dhbpapers/sharpe-frontier.pdf)
- Kelly is sensitive to errors in the mean, and 2× Kelly gives about zero growth — [MacLean, Thorp & Ziemba](https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf); shrink bets under uncertainty — [Baker & McHale](https://ideas.repec.org/a/inm/ordeca/v10y2013i3p189-199.html)

### Inferences
Each mechanism below lists the problem, the proposed alternative, and its trade-offs or status. "Judgement" marks parameters I chose; "established" marks results from the literature.

**Trade score R × (0.5 + c/200)**
- **Problem:** Improper. The optimal report is c = 100 whenever E[R] > 0. LLM confidence clusters at 80–100, so the factor carries little information.
- **Alternative:** Decision score = R_net − τ, with τ ≈ 0.03–0.05 (judgement). Add a separate strictly proper probability score. Optional proper confidence form: s = 0.5R + 0.5(μ̂R − μ̂²/2), with μ̂ = stated expected R, clipped at ≥ −1.
- **Trade-offs / status:** Established: propriety (Gneiting & Raftery) and Theorem 1 (Oesterheld & Conitzer). The coefficients are judgement. It requires changing the prompt to elicit p or μ̂.

**HOLD scoring (missed-move penalty tuned to −0.15, +0.05 chop, 0.25 × lean R)**
- **Problem:** Makes trades with E[R] > −0.3 (at c = 0) beat HOLD, which rewards gambling. The penalty is graded against an after-the-fact move the AI did not forecast. The lean term is a hidden quarter-size trade.
- **Alternative:** HOLD = 0 on the decision score. Add a Brier/log score on a 3-way probability made on every call. Drop the lean. Report coverage and risk–coverage curves.
- **Trade-offs / status:** Established: Chow's reject option and Kalai et al. thresholds. A possible downside is that an AI might hold "too much". That is visible through coverage, and the information score still grades it.

**Vote weight clamp(1 + Σlast40/(n + 10), 0.25, 2)**
- **Problem:** Weight sd ≈ 0.11 at n = 40. A zero-skill AI outweighs a +0.2 R AI 29% of the time. The implied prior is too weak (k = 10 versus a realistic k ≈ 100–150). It ignores overlap.
- **Alternative:** Sleeping-experts Hedge with fixed share: gains rescaled to [0, 1], η ≈ 0.05–0.1, α ≈ 0.002–0.01. Or Bayesian shrinkage with k = σ²/τ², τ ≈ 0.1 R, on n_eff. Benchmark against equal weights out of sample.
- **Trade-offs / status:** Established: Theorem 2.2 / 5.2 bounds and the combination puzzle. The parameters are judgement. Gains in decisions may be small, because three voters with "≥ 2 agree" rarely flip.

**Benching (average < −0.3 after 20+ calls)**
- **Problem:** [SIM] With a 20-call window, even a +0.2 R AI is benched at some point within 500 calls with probability 0.98; with a 40-call window, 0.37. HOLD penalties push honest holders toward the bench.
- **Alternative:** A fixed-share weight floor in place of the bench. If a bench is kept: P(μ < −0.05) ≥ 0.95 with n_eff ≥ 100; keep shadow grading; reinstate symmetrically. Add a CUSUM alarm for human review.
- **Trade-offs / status:** Slower reaction to a truly broken AI, offset by the weight floor at α/N and by the CUSUM alarm.

**Strategy probation (promote after 8 trades if average R > +0.05, retire if < −0.2)**
- **Problem:** [SIM] A zero-edge strategy is promoted 40% of the time and a +0.1 R one 50%, which is a coin flip. With 10 or more candidates, false promotions are near certain. "8 trades" is about 1–3 independent observations after overlap.
- **Alternative:** Skeptical-prior posterior: promote when P(μ > 0) ≥ 0.9–0.95 with n_eff ≥ 30. [SIM] False promotion at zero edge falls to 17% at 0.9; +0.2 R is promoted 94% of the time within 300 trades. Use BHY/FDR across candidates or a t ≥ 3 hurdle. Use discounted Thompson sampling to allocate small exploration trades. Track K for DSR.
- **Trade-offs / status:** Established: HLZ, DSR and the MinTRL logic. The thresholds are judgement. Promotion becomes much slower (median about 100 trades for +0.2 R), which is the honest price of evidence.

**Active retirement (last-20 average R < −0.15)**
- **Problem:** [SIM] Retires a +0.1 R strategy within 200 trades with probability 0.99, and a +0.3 R one with 0.77 (b = 1.5).
- **Alternative:** CUSUM on episode R with k = 0 and h ≈ 25σ_R (about 30 at b = 1.5): 2% false retirement of +0.1 R within 200 trades, 85% detection of −0.2 R. Or ADWIN with δ ≈ 0.01.
- **Trade-offs / status:** Established: CUSUM/ADWIN. The h value is judgement. Detection delay is around 100–200 trades for a −0.2 R decay.

**Daily bias ±0.30**
- **Problem:** Binary grading, so a direction always beats a neutral or uncertain call, and calibration is unmeasured.
- **Alternative:** Elicit p_up and score 0.3 × (1 − 4(p − y)²), a Brier skill score against 0.5. The range is [−0.9, +0.3]; neutral (p = 0.5) scores 0. Alternatively, a log score clipped at [0.05, 0.95].
- **Trade-offs / status:** Established: strictly proper (an affine transform of Brier). The scale is judgement. Penalties for confident misses are asymmetric by design.

**Lot scaling 0.5–1.5× by agreeing weights and strategy average R**
- **Problem:** Sizes on noise: weight sd 0.11, strategy average R SE ≈ 0.43 at n = 8. It scales up after lucky streaks. The risk of over-betting is asymmetric (2× Kelly ≈ zero growth).
- **Alternative:** Fixed 0.25–0.5% risk per episode. Multiplier = clip(μ_post/μ_ref, 0.5, 1.0); go above 1 only with strong evidence. At most 1/4–1/2 Kelly on the posterior edge. Drawdown de-risking. A correlated-exposure cap.
- **Trade-offs / status:** Established: Kelly properties and shrinkage. The numbers are judgement. It gives up some upside if a real edge exists early.

**Drought mode (half size after 48 no-trade decisions)**
- **Problem:** Relaxes selectivity because time passed, not because evidence changed. It likely clusters in low-volatility chop. It mixes exploration with exploitation in the scores.
- **Alternative:** Remove it, or run a budgeted exploration slice at 0.1–0.25× and log it separately. Choose the threshold from the risk–coverage curve.
- **Trade-offs / status:** Judgement.

**Counting (n = calls)**
- **Problem:** Overlap gives variance inflation of about 5–7 for same-direction calls, and correlated pairs add more duplication.
- **Alternative:** Episodes, cross-pair clusters, block bootstrap with block ≥ 16 bars or whole days, and Newey-West with lag ≥ 16 as a fallback.
- **Trade-offs / status:** Established: overlap biases standard errors (Britten-Jones et al., Lo). The variance inflation of 5–7 is [SIM].

**"Bar touching SL and TP = SL"**
- **Problem:** Conservative, but it biases against tighter-stop AIs, which see more ambiguous bars, so cross-AI comparisons are distorted.
- **Alternative:** Resolve ambiguous bars with M1 or tick data, or record them as a separate "ambiguous" outcome and report the share.
- **Trade-offs / status:** My inference; not sourced.

**Additional notes on the synthesis**
- **Validate every change on logged history.** Replay the decision log under old and new rules with walk-forward re-estimation. Report the PBO of the rule set itself if several variants are tried (CSCV with S = 8–16 time blocks). Count every variant tried as a trial for DSR.
- **Expect modest measurable differences.** Given the sample sizes in Q5, many changes will not be statistically distinguishable for months. Choose them on theoretical grounds (propriety, multiplicity, n_eff) rather than on short backtests.

### Gaps
- I could not inspect TriVote's code, so some interactions are assumptions: how HOLD votes enter the weighted majority, whether benched AIs are still graded, and whether ATR is M15 or a higher timeframe. ATR timeframe affects how often trades time out and therefore sd(R).
- All [SIM] numbers assume independent binary SL/TP outcomes (except in Q6) and my HOLD model. They should be re-run on TriVote's real per-call outcome distribution.
- I found no peer-reviewed study of LLM-ensemble trading systems that applies proper scoring, sleeping-experts weighting or MinTRL. The other researchers' notes may cover LLM-specific evidence.
