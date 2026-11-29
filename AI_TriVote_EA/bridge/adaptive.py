"""
Adaptive layer: many strategies (stacked) + machine learning + reinforcement learning + LLM judgement.

    market bars ──> features & regime ──> STRATEGY LIBRARY: 14 deterministic strategies in 4 families ─┐
                                          STACKED arms: 2+ / 3+ strategies agree, or strategies + AIs ─┤
    3 LLM votes + probabilities ───────────────────────────────────────────────────── "ai_vote" arm ─┤
                                                                                                      ├─> CANDIDATES
    REINFORCEMENT LEARNING: contextual bandit (Thompson sampling) learns which arm to trust in which regime;
                            a new or rare arm borrows evidence from its family (hierarchical prior).
    MACHINE LEARNING: ridge "meta-model" predicts each candidate's net R after costs from its context:
                      regime, trend, volatility, momentum, HOW MANY strategies agree / disagree (stacking),
                      and the AIs' probabilities and agreement.

Why not deep RL: a few hundred independent trades a year is far too little data for deep RL on price, which
overfits. A contextual bandit is the form of RL that fits this sample size: it explores at small size, shifts
toward what works per regime, and its skeptical prior (edge ~ N(0, 0.1^2) R) keeps it from chasing luck.
Why many arms are safe here: the bandit and the meta-model are judged as WHOLE systems on their forward record
(champion/challenger with a multiplicity-corrected margin), so a bigger library cannot sneak a lucky arm into
live trading - it can only give the learner more to choose from.

Everything runs in SHADOW first and records its pick before the outcome exists.
"""

from __future__ import annotations

import hashlib
import math
import random

from learning import Bar, atr_from_bars, mean

FAMILY = {
    # trend following
    "trend_pullback": "trend", "ema_cross": "trend", "macd_trend": "trend", "momentum_h1": "trend",
    "tsmom_d1": "trend",
    # breakouts
    "breakout_20": "breakout", "donchian_d1": "breakout", "squeeze_break": "breakout", "inside_bar": "breakout",
    # mean reversion
    "mean_reversion": "reversion", "rsi_reversion": "reversion", "range_fade": "reversion",
    # price levels
    "round_break": "levels", "prev_day_break": "levels",
    # stacked / confluence
    "stack2": "stack", "stack3": "stack", "stack_ai": "stack",
    # the LLMs
    "ai_vote": "ai",
}
ARMS_DOC = {
    "trend_pullback": "D1 trend; H1 dipped to its EMA20 and closed back with the trend",
    "ema_cross": "H1 EMA20 crosses EMA50 in the D1 trend direction",
    "macd_trend": "H1 MACD histogram turns with the D1 trend",
    "momentum_h1": "20-bar H1 move above 1 ATR*sqrt(20) with the EMA20 slope agreeing",
    "tsmom_d1": "60-day time-series momentum (sign of the 3-month move, if clearly non-zero); once per new D1 bar",
    "breakout_20": "H1 close beyond the 20-bar high/low, not against the D1 trend",
    "donchian_d1": "last D1 close beyond the prior 20-day high/low; once per new D1 bar",
    "squeeze_break": "H1 Bollinger width in its lowest 20% of 100 bars, then a close outside the band",
    "inside_bar": "H1 inside bar, then a close beyond it in the D1 trend direction",
    "mean_reversion": "no D1 trend; H1 close more than 2 sd from its 20-bar mean, fade it",
    "rsi_reversion": "no D1 trend; H1 RSI(14) below 25 / above 75, fade it",
    "range_fade": "no D1 trend; H1 close in the outer 10% of its 20-bar range after a reversal candle",
    "round_break": "H1 close at least 0.25 ATR through a round number (stops cluster beyond them, Osler)",
    "prev_day_break": "H1 close beyond the previous day's high/low with the D1 trend",
    "stack2": "at least 2 strategies agree on a side and none disagree",
    "stack3": "at least 3 strategies agree on a side and none disagree",
    "stack_ai": "at least 2 strategies agree and the 3-AI vote agrees with them",
    "ai_vote": "the 3-AI majority vote",
}
STRATEGIES = tuple(k for k, f in FAMILY.items() if f not in ("stack", "ai"))
FAMILIES = ("trend", "breakout", "reversion", "levels", "stack", "ai")


# ---------------------------------------------------------------- small numeric helpers
def sma(vals: list[float], n: int) -> float:
    return sum(vals[-n:]) / n if len(vals) >= n else 0.0


def ema_series(vals: list[float], n: int) -> list[float]:
    if not vals:
        return []
    k, out = 2 / (n + 1), [vals[0]]
    for v in vals[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def stdev(vals: list[float]) -> float:
    if len(vals) < 2:
        return 0.0
    m = mean(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))


def rsi(vals: list[float], n: int = 14) -> float:
    if len(vals) < n + 1:
        return 50.0
    gains = [max(b - a, 0.0) for a, b in zip(vals[-n - 1:-1], vals[-n:])]
    losses = [max(a - b, 0.0) for a, b in zip(vals[-n - 1:-1], vals[-n:])]
    g, l_ = sum(gains) / n, sum(losses) / n
    return 100.0 if l_ == 0 else 100 - 100 / (1 + g / l_)


def round_step(price: float, digits: int, symbol: str = "") -> float:
    s = symbol.upper()
    metal = s.startswith(("XAU", "XAG", "XPT", "XPD")) or price > 500
    if not metal and digits in (3, 5):
        return 500 * 10 ** (-digits)
    return 5.0 * 10 ** (math.floor(math.log10(price)) - 2) if price > 0 else 0.0


# ---------------------------------------------------------------- features and regime
def compute_features(h1: list[Bar], d1: list[Bar], hour: int = 0, digits: int = 5, symbol: str = "") -> dict | None:
    """Context from CLOSED H1 / D1 bars only. None when there is not enough history."""
    if len(h1) < 60 or len(d1) < 55:
        return None
    c1, cd = [b.close for b in h1], [b.close for b in d1]
    atr_h1, atr_d1 = atr_from_bars(h1), atr_from_bars(d1)
    if atr_h1 <= 0 or atr_d1 <= 0:
        return None
    s20, s50 = sma(cd, 20), sma(cd, 50)
    d1_trend = 1 if cd[-1] > s20 > s50 else (-1 if cd[-1] < s20 < s50 else 0)
    hist = [atr_from_bars(d1[:i]) for i in range(max(16, len(d1) - 250), len(d1) + 1)]
    vol_pct = sum(a <= atr_d1 for a in hist) / len(hist)
    e20, e50 = ema_series(c1, 20), ema_series(c1, 50)
    macd = [a - b for a, b in zip(ema_series(c1, 12), ema_series(c1, 26))]
    sig = ema_series(macd, 9)
    hh, ll = max(b.high for b in h1[-21:-1]), min(b.low for b in h1[-21:-1])
    sd20 = stdev(c1[-20:])
    f = {
        "d1_trend": d1_trend,
        "trend_strength": round((s20 - s50) / atr_d1, 4),
        "vol_pct": round(vol_pct, 4),
        "slope_h1": round((e20[-1] - e20[-6]) / atr_h1, 4),
        "ret20": round((c1[-1] - c1[-21]) / (atr_h1 * math.sqrt(20)), 4),
        "z20": round((c1[-1] - sma(c1, 20)) / sd20, 4) if sd20 > 0 else 0.0,
        "range_pos": round((c1[-1] - ll) / (hh - ll), 4) if hh > ll else 0.5,
        "rsi14": round(rsi(c1, 14), 2),
        "hour": int(hour) % 24,
        # raw values the strategies need
        "_close": c1[-1], "_open": h1[-1].open, "_prev_low": h1[-2].low, "_prev_high": h1[-2].high,
        "_prev_close": c1[-2], "_ema20": e20[-1], "_ema20_prev": e20[-2], "_ema50": e50[-1], "_ema50_prev": e50[-2],
        "_macd_h": macd[-1] - sig[-1], "_macd_h_prev": macd[-2] - sig[-2], "_hh": hh, "_ll": ll,
        "_atr_h1": atr_h1, "_step": round_step(c1[-1], digits, symbol),
        "_d1_close": cd[-1], "_d1_hh": max(b.high for b in d1[-21:-1]), "_d1_ll": min(b.low for b in d1[-21:-1]),
        "_pd_high": d1[-1].high, "_pd_low": d1[-1].low,
        "_inside": h1[-2].high <= h1[-3].high and h1[-2].low >= h1[-3].low,
        "_ib_high": h1[-2].high, "_ib_low": h1[-2].low,
        # a D1 bar closed during the last H1 bar: daily strategies fire once per day, not on every H1 bar
        "_d1_new": h1[-1].time >= d1[-1].time + 86400 > h1[-2].time,
    }
    if len(cd) >= 61:
        f["tsmom"] = round((cd[-1] - cd[-61]) / (atr_d1 * math.sqrt(60)), 4)
    if len(c1) >= 121:
        widths = [stdev(c1[i - 20:i]) for i in range(len(c1) - 100, len(c1))]
        f["_squeeze"] = widths[-2] <= sorted(widths)[len(widths) // 5]
        f["_bb_up"], f["_bb_dn"] = sma(c1, 20) + 2 * widths[-1], sma(c1, 20) - 2 * widths[-1]
    return f


def regime_of(f: dict) -> str:
    trend = {1: "up", -1: "down"}.get(f["d1_trend"], "range")
    return f"{trend}-{'hivol' if f['vol_pct'] >= 0.7 else 'lovol'}"


# ---------------------------------------------------------------- strategy library (deterministic)
def strategy_signals(f: dict) -> dict[str, str]:
    out = {}
    c, o, t, a = f["_close"], f["_open"], f["d1_trend"], f["_atr_h1"]

    def put(name, cond_buy, cond_sell):
        if cond_buy:
            out[name] = "BUY"
        elif cond_sell:
            out[name] = "SELL"

    # trend
    put("trend_pullback", t == 1 and f["_prev_low"] <= f["_ema20_prev"] and c > f["_ema20"] and c > o,
        t == -1 and f["_prev_high"] >= f["_ema20_prev"] and c < f["_ema20"] and c < o)
    put("ema_cross", t == 1 and f["_ema20_prev"] <= f["_ema50_prev"] and f["_ema20"] > f["_ema50"],
        t == -1 and f["_ema20_prev"] >= f["_ema50_prev"] and f["_ema20"] < f["_ema50"])
    put("macd_trend", t == 1 and f["_macd_h_prev"] <= 0 < f["_macd_h"],
        t == -1 and f["_macd_h_prev"] >= 0 > f["_macd_h"])
    put("momentum_h1", f["ret20"] >= 1 and f["slope_h1"] > 0, f["ret20"] <= -1 and f["slope_h1"] < 0)
    if "tsmom" in f and f.get("_d1_new"):
        put("tsmom_d1", f["tsmom"] >= 0.5, f["tsmom"] <= -0.5)
    # breakouts
    put("breakout_20", c > f["_hh"] and t >= 0, c < f["_ll"] and t <= 0)
    if f.get("_d1_new"):
        put("donchian_d1", f["_d1_close"] > f["_d1_hh"], f["_d1_close"] < f["_d1_ll"])
    if f.get("_squeeze"):
        put("squeeze_break", c > f["_bb_up"], c < f["_bb_dn"])
    if f["_inside"]:
        put("inside_bar", t >= 0 and c > f["_ib_high"], t <= 0 and c < f["_ib_low"])
    # mean reversion (only without a D1 trend)
    if t == 0:
        put("mean_reversion", f["z20"] <= -2, f["z20"] >= 2)
        put("rsi_reversion", f["rsi14"] < 25, f["rsi14"] > 75)
        put("range_fade", f["range_pos"] <= 0.1 and c > o, f["range_pos"] >= 0.9 and c < o)
    # levels
    step, pc = f["_step"], f["_prev_close"]
    if step > 0:
        level_up, level_dn = math.floor(c / step) * step, math.ceil(c / step) * step
        put("round_break", pc < level_up <= c - 0.25 * a, pc > level_dn >= c + 0.25 * a)
    put("prev_day_break", t >= 0 and pc <= f["_pd_high"] < c, t <= 0 and pc >= f["_pd_low"] > c)
    return out


def all_candidates(strat: dict[str, str], vote: str | None) -> dict[str, str]:
    """Strategies + stacked (confluence) arms + the AI vote."""
    cands = dict(strat)
    n_buy = sum(v == "BUY" for v in strat.values())
    n_sell = sum(v == "SELL" for v in strat.values())
    for side, n, other in (("BUY", n_buy, n_sell), ("SELL", n_sell, n_buy)):
        if n >= 2 and other == 0:
            cands["stack2"] = side
            if n >= 3:
                cands["stack3"] = side
            if vote == side:
                cands["stack_ai"] = side
    if vote:
        cands["ai_vote"] = vote
    return cands


def agreement(strat: dict[str, str], side: str) -> tuple[int, int]:
    return (sum(v == side for v in strat.values()), sum(v and v != side for v in strat.values()))


# ---------------------------------------------------------------- reinforcement learning: contextual bandit
def _rng(req_id: str, salt: str) -> random.Random:
    return random.Random(int(hashlib.sha256(f"{req_id}|{salt}".encode()).hexdigest(), 16))


def posterior(vals: list[float], prior_mean: float, prior_sd: float, sd_floor: float) -> tuple[float, float]:
    """Normal posterior of a mean with a N(prior_mean, prior_sd^2) prior."""
    n = len(vals)
    if n == 0:
        return prior_mean, prior_sd
    s = max(stdev(vals), sd_floor)
    prec = n / s ** 2 + 1 / prior_sd ** 2
    return (n * mean(vals) / s ** 2 + prior_mean / prior_sd ** 2) / prec, math.sqrt(1 / prec)


def arm_posterior(vals_regime: list[float], vals_all: list[float], prior_sd: float, sd_floor: float,
                  vals_family: list[float] | None = None) -> tuple[float, float]:
    """Three-level hierarchy: family (prior 0) -> arm across regimes -> arm in this regime."""
    fam_m, _ = posterior(vals_family or [], 0.0, prior_sd, sd_floor)
    arm_m, _ = posterior(vals_all, fam_m, prior_sd, sd_floor)
    return posterior(vals_regime, arm_m, prior_sd, sd_floor)


def bandit_choice(req_id: str, candidates: dict[str, str], regime: str, arm_reg: dict, arm_all: dict,
                  prior_sd: float = 0.10, sd_floor: float = 0.5, fam_all: dict | None = None) -> dict:
    """Thompson sampling over the arms that have a signal now. Picks the arm with the highest sampled edge,
    or stays flat when no sample is positive. Reproducible (seeded by the request id)."""
    rng = _rng(req_id, "bandit")
    fam_all = fam_all or {}
    best = {"arm": None, "side": None, "sample": 0.0, "p_edge": 0.5}
    for arm in sorted(candidates):
        pm, ps = arm_posterior(arm_reg.get((arm, regime), []), arm_all.get(arm, []), prior_sd, sd_floor,
                               fam_all.get(FAMILY.get(arm, "")))
        smp = rng.gauss(pm, ps)
        if smp > best["sample"]:
            p_edge = 0.5 * (1 + math.erf(pm / (ps * math.sqrt(2))))
            best = {"arm": arm, "side": candidates[arm], "sample": round(smp, 4), "p_edge": round(p_edge, 3)}
    return best


# ---------------------------------------------------------------- machine learning: ridge meta-model
FEATURE_NAMES = ["bias", "trend", "trend_strength", "slope", "ret20", "z20", "range_pos", "rsi", "tsmom", "vol_pct",
                 "ai_edge", "ai_for", "ai_against", "strats_for", "strats_against"] + \
                [f"family_{x}" for x in FAMILIES] + ["hivol"]


def candidate_vector(f: dict, arm: str, side: str, ai: dict, strat: dict | None = None) -> list[float]:
    """Direction-signed features (+ = supports this side), incl. how many strategies agree / disagree."""
    sg = 1.0 if side == "BUY" else -1.0
    n_for, n_against = agreement(strat or {}, side)
    fam = FAMILY.get(arm, "")
    v = [1.0, sg * f["d1_trend"], sg * f["trend_strength"], sg * f["slope_h1"], sg * f["ret20"], sg * f["z20"],
         sg * (f["range_pos"] - 0.5), sg * (f.get("rsi14", 50.0) - 50) / 25, sg * f.get("tsmom", 0.0), f["vol_pct"],
         sg * ai.get("edge", 0.0), ai.get("buy" if side == "BUY" else "sell", 0) / 3.0,
         ai.get("sell" if side == "BUY" else "buy", 0) / 3.0, min(n_for, 5) / 5.0, min(n_against, 5) / 5.0]
    v += [1.0 if fam == x else 0.0 for x in FAMILIES]
    v.append(1.0 if f["vol_pct"] >= 0.7 else 0.0)
    return [max(-5.0, min(5.0, x)) for x in v]


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            continue
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col and m[r][col]:
                fac = m[r][col] / m[col][col]
                m[r] = [x - fac * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-12 else 0.0 for i in range(n)]


def fit_ridge(samples: list[tuple[list[float], float]], l2: float = 20.0) -> list[float] | None:
    """Ridge regression of net R on the candidate vector (strong L2 = skeptical; the bias is not penalised)."""
    if not samples:
        return None
    d = len(samples[0][0])
    xtx = [[0.0] * d for _ in range(d)]
    xty = [0.0] * d
    for x, y in samples:
        for i in range(d):
            xty[i] += x[i] * y
            xi = x[i]
            for j in range(d):
                xtx[i][j] += xi * x[j]
    for i in range(1, d):
        xtx[i][i] += l2
    return _solve(xtx, xty)


def predict(w: list[float], x: list[float]) -> float:
    return sum(a * b for a, b in zip(w, x))


def meta_choice(w: list[float] | None, f: dict, candidates: dict[str, str], ai: dict, margin: float = 0.05,
                strat: dict | None = None) -> dict:
    """The candidate with the highest predicted net R, if it clears the margin; otherwise flat."""
    best = {"arm": None, "side": None, "pred": 0.0}
    if not w:
        return best
    for arm in sorted(candidates):
        x = candidate_vector(f, arm, candidates[arm], ai, strat)
        if len(x) != len(w):          # model fitted on an older feature layout: wait for the refit
            return best
        p = predict(w, x)
        if p > margin and p > best["pred"]:
            best = {"arm": arm, "side": candidates[arm], "pred": round(p, 4)}
    return best
