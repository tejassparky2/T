"""
Adaptive layer: many strategies + machine learning + reinforcement learning + LLM judgement.

    market bars ──> features & regime ──> STRATEGY LIBRARY (5 deterministic strategies) ─┐
    3 LLM votes + probabilities ─────────────────────────────────────── "ai_vote" arm ──┤
                                                                                        ├─> CANDIDATES
    REINFORCEMENT LEARNING: contextual bandit (Thompson sampling) learns which arm to trust in which regime
    MACHINE LEARNING: ridge "meta-model" predicts each candidate's net R after costs from its context
                      (regime, trend, volatility, momentum, the AIs' probabilities and agreement)

Why these and not deep RL: a few hundred independent trades a year is far too little data for deep RL on price,
which overfits. A contextual bandit is the form of RL that fits this sample size: it explores at small size,
shifts toward what works per regime, and its skeptical prior (edge ~ N(0, 0.1^2) R) keeps it from chasing luck.
The meta-model is trained walk-forward on outcomes that were already known at the time (never the future).

Everything here runs in SHADOW first: the bandit and the meta-model each record their pick before the outcome
exists, are graded like every other stream, and can take over live decisions only as a champion/challenger
("decision_source") that beats the current champion forward, with the multiplicity-corrected margin.
"""

from __future__ import annotations

import hashlib
import math
import random

from learning import Bar, atr_from_bars, mean, summarize

ARMS_DOC = {
    "trend_pullback": "D1 trend up/down; H1 dipped to its EMA20 and closed back with the trend",
    "breakout_20": "H1 close beyond the 20-bar high/low, not against the D1 trend",
    "mean_reversion": "no D1 trend; H1 close more than 2 sd from its 20-bar mean, fade it",
    "momentum_h1": "20-bar H1 move above 1 ATR*sqrt(20) with the EMA20 slope agreeing",
    "round_break": "H1 close decisively through a round number (stops cluster beyond them, Osler)",
    "ai_vote": "the 3-AI majority vote",
}
STRATEGIES = tuple(k for k in ARMS_DOC if k != "ai_vote")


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
    hist = [atr_from_bars(d1[:i]) for i in range(16, len(d1) + 1)]
    vol_pct = sum(a <= atr_d1 for a in hist) / len(hist)
    e20 = ema_series(c1, 20)
    hh, ll = max(b.high for b in h1[-21:-1]), min(b.low for b in h1[-21:-1])
    sd20 = stdev(c1[-20:])
    step = round_step(c1[-1], digits, symbol)
    return {
        "d1_trend": d1_trend,
        "trend_strength": round((s20 - s50) / atr_d1, 4),
        "vol_pct": round(vol_pct, 4),
        "slope_h1": round((e20[-1] - e20[-6]) / atr_h1, 4),
        "ret20": round((c1[-1] - c1[-21]) / (atr_h1 * math.sqrt(20)), 4),
        "z20": round((c1[-1] - sma(c1, 20)) / sd20, 4) if sd20 > 0 else 0.0,
        "range_pos": round((c1[-1] - ll) / (hh - ll), 4) if hh > ll else 0.5,
        "hour": int(hour) % 24,
        # raw values the strategies need
        "_close": c1[-1], "_open": h1[-1].open, "_prev_low": h1[-2].low, "_prev_high": h1[-2].high,
        "_prev_close": c1[-2], "_ema20": e20[-1], "_ema20_prev": e20[-2], "_hh": hh, "_ll": ll,
        "_atr_h1": atr_h1, "_step": step,
    }


def regime_of(f: dict) -> str:
    trend = {1: "up", -1: "down"}.get(f["d1_trend"], "range")
    return f"{trend}-{'hivol' if f['vol_pct'] >= 0.7 else 'lovol'}"


# ---------------------------------------------------------------- strategy library (deterministic)
def strategy_signals(f: dict) -> dict[str, str]:
    out = {}
    c, o, t = f["_close"], f["_open"], f["d1_trend"]
    if t == 1 and f["_prev_low"] <= f["_ema20_prev"] and c > f["_ema20"] and c > o:
        out["trend_pullback"] = "BUY"
    elif t == -1 and f["_prev_high"] >= f["_ema20_prev"] and c < f["_ema20"] and c < o:
        out["trend_pullback"] = "SELL"
    if c > f["_hh"] and t >= 0:
        out["breakout_20"] = "BUY"
    elif c < f["_ll"] and t <= 0:
        out["breakout_20"] = "SELL"
    if t == 0 and f["z20"] <= -2:
        out["mean_reversion"] = "BUY"
    elif t == 0 and f["z20"] >= 2:
        out["mean_reversion"] = "SELL"
    if f["ret20"] >= 1 and f["slope_h1"] > 0:
        out["momentum_h1"] = "BUY"
    elif f["ret20"] <= -1 and f["slope_h1"] < 0:
        out["momentum_h1"] = "SELL"
    step, pc, a = f["_step"], f["_prev_close"], f["_atr_h1"]
    if step > 0:
        level_up = math.floor(c / step) * step               # highest round level at or below the close
        level_dn = math.ceil(c / step) * step
        if pc < level_up <= c - 0.25 * a:         # decisive: closed at least 0.25 ATR beyond
            out["round_break"] = "BUY"
        elif pc > level_dn >= c + 0.25 * a:
            out["round_break"] = "SELL"
    return out


# ---------------------------------------------------------------- reinforcement learning: contextual bandit
def _rng(req_id: str, salt: str) -> random.Random:
    return random.Random(int(hashlib.sha256(f"{req_id}|{salt}".encode()).hexdigest(), 16))


def arm_posterior(vals_regime: list[float], vals_all: list[float], prior_sd: float, sd_floor: float) -> tuple[float, float]:
    """Hierarchical normal posterior of an arm's edge in one regime: the arm's all-regime posterior is the prior."""
    s_all = summarize(vals_all, prior_sd, sd_floor)
    n = len(vals_regime)
    if n == 0:
        return s_all["post_mean"], prior_sd
    m = mean(vals_regime)
    s = max(stdev(vals_regime), sd_floor)
    prec = n / s ** 2 + 1 / prior_sd ** 2
    return (n * m / s ** 2 + s_all["post_mean"] / prior_sd ** 2) / prec, math.sqrt(1 / prec)


def bandit_choice(req_id: str, candidates: dict[str, str], regime: str, arm_reg: dict, arm_all: dict,
                  prior_sd: float = 0.10, sd_floor: float = 0.5) -> dict:
    """Thompson sampling over the arms that have a signal now. Picks the arm with the highest sampled edge,
    or stays flat when no sample is positive. Reproducible (seeded by the request id)."""
    rng = _rng(req_id, "bandit")
    best = {"arm": None, "side": None, "sample": 0.0, "p_edge": 0.5}
    for arm in sorted(candidates):
        pm, ps = arm_posterior(arm_reg.get((arm, regime), []), arm_all.get(arm, []), prior_sd, sd_floor)
        smp = rng.gauss(pm, ps)
        if smp > best["sample"]:
            p_edge = 0.5 * (1 + math.erf(pm / (ps * math.sqrt(2))))
            best = {"arm": arm, "side": candidates[arm], "sample": round(smp, 4), "p_edge": round(p_edge, 3)}
    return best


# ---------------------------------------------------------------- machine learning: ridge meta-model
FEATURE_NAMES = ["bias", "trend", "trend_strength", "slope", "ret20", "z20", "range_pos", "vol_pct",
                 "ai_edge", "ai_for", "ai_against"] + [f"arm_{a}" for a in ARMS_DOC] + ["hivol"]


def candidate_vector(f: dict, arm: str, side: str, ai: dict) -> list[float]:
    """Direction-signed features: +1 means 'supports this side'."""
    sg = 1.0 if side == "BUY" else -1.0
    v = [1.0, sg * f["d1_trend"], sg * f["trend_strength"], sg * f["slope_h1"], sg * f["ret20"], sg * f["z20"],
         sg * (f["range_pos"] - 0.5), f["vol_pct"], sg * ai.get("edge", 0.0),
         ai.get("buy" if side == "BUY" else "sell", 0) / 3.0, ai.get("sell" if side == "BUY" else "buy", 0) / 3.0]
    v += [1.0 if arm == a else 0.0 for a in ARMS_DOC]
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


def meta_choice(w: list[float] | None, f: dict, candidates: dict[str, str], ai: dict, margin: float = 0.05) -> dict:
    """The candidate with the highest predicted net R, if it clears the margin; otherwise flat."""
    best = {"arm": None, "side": None, "pred": 0.0}
    if not w:
        return best
    for arm in sorted(candidates):
        p = predict(w, candidate_vector(f, arm, candidates[arm], ai))
        if p > margin and p > best["pred"]:
            best = {"arm": arm, "side": candidates[arm], "pred": round(p, 4)}
    return best
