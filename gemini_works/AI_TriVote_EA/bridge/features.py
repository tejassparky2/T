"""
Deterministic numeric feature engineering, Osler round-number structure,
quant candidate generation, and null baselines for AI TriVote v3.

Design rationale:
  * Frontier VLMs read printed/text numbers far more accurately than chart axes
    (FinChart-Bench; Miyazaki et al. 2026). All decision-critical metrics are
    computed deterministically from MT5-exported OHLC bars.
  * Quantitative candidates implement the two FX mechanisms with solid empirical
    support: D1/H4 trend alignment + pullback (Moskowitz, Ooi & Pedersen 2012)
    and round-number order clustering (Osler, NY Fed SR125 / JF 2003).
  * Deterministic null baselines (D1-trend, seeded random, always-flat) run on
    every bar so live forward logs can prove whether the LLM layer adds edge.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float


def read_bars(path: Path, drop_forming: bool = True) -> list[Bar]:
    """Read MT5-exported CSV (time,open,high,low,close), sorted oldest-first."""
    if not path.exists():
        return []
    bars: list[Bar] = []
    for line in path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()[1:]:
        p = line.strip().split(",")
        if len(p) < 5:
            continue
        try:
            bars.append(Bar(int(p[0]), float(p[1]), float(p[2]), float(p[3]), float(p[4])))
        except ValueError:
            continue
    bars.sort(key=lambda b: b.time)
    if drop_forming and bars:
        return bars[:-1]
    return bars


# --------------------------------------------------------------------------------------------
# Deterministic indicators (pure Python, zero external deps)
# --------------------------------------------------------------------------------------------
def ema_series(values: list[float], period: int) -> list[float]:
    if not values or period <= 0:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1.0 - alpha) * out[-1])
    return out


def wilder_atr(bars: list[Bar], period: int = 14) -> float:
    """Wilder's RMA Average True Range on closed bars."""
    if len(bars) < period + 1:
        if len(bars) >= 2:
            trs = [max(b.high, p.close) - min(b.low, p.close) for p, b in zip(bars[:-1], bars[1:])]
            return sum(trs) / len(trs)
        return 0.0
    trs = [max(b.high, p.close) - min(b.low, p.close) for p, b in zip(bars[:-1], bars[1:])]
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def calc_rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for a, b in zip(closes[:-1], closes[1:]):
        diff = b - a
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_g = (avg_g * (period - 1) + g) / period
        avg_l = (avg_l * (period - 1) + l) / period
    if avg_l <= 1e-12:
        return 100.0 if avg_g > 0 else 50.0
    rs = avg_g / avg_l
    return 100.0 - (100.0 / (1.0 + rs))


def calc_adx(bars: list[Bar], period: int = 14) -> tuple[float, float, float]:
    """Return (ADX, +DI, -DI) using Wilder smoothing."""
    if len(bars) < period * 2 + 1:
        return 0.0, 0.0, 0.0
    trs, plus_dm, minus_dm = [], [], []
    for p, b in zip(bars[:-1], bars[1:]):
        tr = max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close))
        up = b.high - p.high
        dn = p.low - b.low
        trs.append(tr)
        plus_dm.append(up if (up > dn and up > 0) else 0.0)
        minus_dm.append(dn if (dn > up and dn > 0) else 0.0)

    tr_s = sum(trs[:period])
    p_s = sum(plus_dm[:period])
    m_s = sum(minus_dm[:period])
    dxs: list[float] = []
    p_di = m_di = 0.0
    for i in range(period, len(trs)):
        tr_s = tr_s - (tr_s / period) + trs[i]
        p_s = p_s - (p_s / period) + plus_dm[i]
        m_s = m_s - (m_s / period) + minus_dm[i]
        p_di = 100.0 * p_s / tr_s if tr_s > 1e-12 else 0.0
        m_di = 100.0 * m_s / tr_s if tr_s > 1e-12 else 0.0
        denom = p_di + m_di
        dxs.append(100.0 * abs(p_di - m_di) / denom if denom > 1e-12 else 0.0)

    if len(dxs) < period:
        adx = sum(dxs) / len(dxs) if dxs else 0.0
        return adx, p_di, m_di
    adx = sum(dxs[:period]) / period
    for dx in dxs[period:]:
        adx = (adx * (period - 1) + dx) / period
    return adx, p_di, m_di


def ewma_vol_percentile(d1_bars: list[Bar], half_life: int = 20) -> tuple[float, float]:
    """20-day half-life EWMA annualized daily volatility and its empirical percentile (Harvey et al. 2018)."""
    if len(d1_bars) < 25:
        return 0.0, 0.5
    rets = [math.log(b.close / p.close) for p, b in zip(d1_bars[:-1], d1_bars[1:]) if p.close > 0 and b.close > 0]
    if len(rets) < 20:
        return 0.0, 0.5
    lam = 0.5 ** (1.0 / half_life)
    var = sum(r * r for r in rets[:20]) / 20.0
    vols: list[float] = []
    for r in rets[20:]:
        var = lam * var + (1.0 - lam) * (r * r)
        vols.append(math.sqrt(max(var, 0.0) * 252.0))
    if not vols:
        return 0.0, 0.5
    cur = vols[-1]
    lookback = vols[-252:]
    pct = sum(v <= cur for v in lookback) / len(lookback)
    return cur, pct


def round_number_step(symbol: str, price: float) -> float:
    """Major psychological round-number increment (00 levels) per Osler (NY Fed SR125)."""
    s = "".join(ch for ch in symbol.upper() if ch.isalnum())
    if s.startswith("XAU") or "GOLD" in s:
        return 50.0 if price >= 2000 else 25.0
    if s.startswith("XAG") or "SILVER" in s:
        return 1.0
    if "JPY" in s:
        return 1.0
    if price >= 50.0:
        return 1.0
    if price >= 5.0:
        return 0.10
    return 0.0100


def nearest_round_levels(symbol: str, price: float) -> dict[str, float]:
    """Return nearest major (00) and half (50) round numbers above and below price."""
    step = round_number_step(symbol, price)
    half = step / 2.0
    below_major = math.floor(price / step) * step
    above_major = below_major + step
    below_half = math.floor(price / half) * half
    above_half = below_half + half
    nearest = below_major if abs(price - below_major) <= abs(above_major - price) else above_major
    return {
        "major_step": step,
        "major_below": round(below_major, 5),
        "major_above": round(above_major, 5),
        "half_below": round(below_half, 5),
        "half_above": round(above_half, 5),
        "nearest_major": round(nearest, 5),
        "dist_nearest_major": round(abs(price - nearest), 6),
    }


def classify_usd_sign(symbol: str, direction: str) -> int:
    """Return +1 if position is net Long USD, -1 if net Short USD, 0 if non-USD cross."""
    s = "".join(ch for ch in symbol.upper() if ch.isalnum())
    sign = 1 if direction.upper() == "BUY" else (-1 if direction.upper() == "SELL" else 0)
    if sign == 0:
        return 0
    if s.startswith("USD"):
        return sign
    if len(s) >= 6 and s[3:6] == "USD":
        return -sign
    if s.startswith(("XAU", "XAG", "XPT", "XPD", "GOLD", "SILVER")) and ("USD" in s or len(s) <= 6):
        return -sign
    return 0


def utc_session_info(ts_utc: int) -> dict[str, Any]:
    """Session classification & microstructure blackout flags from UTC unix timestamp."""
    t = dt.datetime.fromtimestamp(ts_utc, tz=dt.timezone.utc)
    hh, mm, wd = t.hour, t.minute, t.weekday()
    mins = hh * 60 + mm
    if wd >= 5 or (wd == 4 and hh >= 21) or (wd == 6 and hh < 21):
        session = "WEEKEND_CLOSED"
    elif 0 <= hh < 7:
        session = "ASIA"
    elif 7 <= hh < 12:
        session = "LONDON"
    elif 12 <= hh < 16:
        session = "LONDON_NY_OVERLAP"
    elif 16 <= hh < 21:
        session = "NY_PM"
    else:
        session = "ROLLOVER"

    # Last 2 weekdays of calendar month (heavier WM/R month-end rebalancing)
    next_day = t + dt.timedelta(days=1)
    is_month_end = (next_day.month != t.month) or ((t + dt.timedelta(days=2)).month != t.month and wd == 4)
    pad = 5 if is_month_end else 0
    # 15:00 UTC covers both 3pm GMT option expiry and UK BST 4pm London fix; 16:00 UTC covers UK GMT 4pm fix
    in_fix = ((15 * 60 - 5 - pad) <= mins <= (15 * 60 + 5 + pad)) or (
        (16 * 60 - 5 - pad) <= mins <= (16 * 60 + 5 + pad)
    )
    in_rollover = (21 * 60 + 50 <= mins <= 22 * 60 + 15) or (0 <= mins <= 15)
    return {
        "utc_iso": t.strftime("%Y-%m-%d %H:%M UTC"),
        "session": session,
        "weekday": wd,
        "is_month_end": is_month_end,
        "in_fix_window": in_fix,
        "in_rollover_or_tokyo_open": in_rollover,
        "is_friday_late": wd == 4 and hh >= 18,
    }


# --------------------------------------------------------------------------------------------
# Full feature snapshot for one symbol
# --------------------------------------------------------------------------------------------
def compute_features(
    symbol: str,
    bid: float,
    ask: float,
    ts_utc: int,
    bars_h1: list[Bar],
    bars_h4: list[Bar],
    bars_d1: list[Bar],
    bars_m15: list[Bar] | None = None,
    hourly_median_spread: float | None = None,
) -> dict[str, Any]:
    """Compute a complete, auditable numeric feature vector for LLMs & deterministic candidates."""
    mid = (bid + ask) / 2.0 if (bid > 0 and ask > 0) else (bars_h1[-1].close if bars_h1 else 0.0)
    spread = max(ask - bid, 0.0)
    atr_m15 = wilder_atr(bars_m15 or [], 14)
    atr_h1 = wilder_atr(bars_h1, 14)
    atr_h4 = wilder_atr(bars_h4, 14)
    atr_d1 = wilder_atr(bars_d1, 14)
    ref_atr = atr_h1 or atr_m15 or (abs(mid) * 0.001) or 1e-4

    def tf_summary(bars: list[Bar], atr_val: float) -> dict[str, Any]:
        if len(bars) < 5:
            return {"available": False}
        closes = [b.close for b in bars]
        e20 = ema_series(closes, 20)
        e50 = ema_series(closes, 50)
        e200 = ema_series(closes, 200)
        adx, pdi, mdi = calc_adx(bars, 14)
        rsi = calc_rsi(closes, 14)
        denom = atr_val if atr_val > 1e-12 else (abs(closes[-1]) * 0.001 or 1e-4)
        slope20 = (e20[-1] - e20[max(0, len(e20) - 6)]) / denom
        hi20 = max(b.high for b in bars[-20:])
        lo20 = min(b.low for b in bars[-20:])
        last = bars[-1]
        body = last.close - last.open
        rng = max(last.high - last.low, 1e-12)
        return {
            "available": True,
            "close": round(last.close, 5),
            "atr": round(atr_val, 6),
            "ema20": round(e20[-1], 5),
            "ema50": round(e50[-1], 5),
            "ema200": round(e200[-1], 5),
            "dist_ema20_atr": round((last.close - e20[-1]) / denom, 3),
            "dist_ema50_atr": round((last.close - e50[-1]) / denom, 3),
            "dist_ema200_atr": round((last.close - e200[-1]) / denom, 3),
            "ema20_slope_atr": round(slope20, 3),
            "rsi14": round(rsi, 2),
            "adx14": round(adx, 2),
            "plus_di": round(pdi, 2),
            "minus_di": round(mdi, 2),
            "swing_high_20": round(hi20, 5),
            "swing_low_20": round(lo20, 5),
            "dist_swing_high_atr": round((hi20 - last.close) / denom, 3),
            "dist_swing_low_atr": round((last.close - lo20) / denom, 3),
            "last_bar_body_ratio": round(body / rng, 3),
            "upper_wick_ratio": round((last.high - max(last.open, last.close)) / rng, 3),
            "lower_wick_ratio": round((min(last.open, last.close) - last.low) / rng, 3),
        }

    h1_f = tf_summary(bars_h1, atr_h1)
    h4_f = tf_summary(bars_h4, atr_h4)
    d1_f = tf_summary(bars_d1, atr_d1)

    # Explicit regime classification (logged on every call so filter alpha is auditable)
    d1_dir = "UP" if (d1_f.get("available") and d1_f["ema20"] > d1_f["ema50"] and d1_f["close"] > d1_f["ema50"]) else (
        "DOWN" if (d1_f.get("available") and d1_f["ema20"] < d1_f["ema50"] and d1_f["close"] < d1_f["ema50"]) else "FLAT"
    )
    h4_dir = "UP" if (h4_f.get("available") and h4_f["ema20"] > h4_f["ema50"]) else (
        "DOWN" if (h4_f.get("available") and h4_f["ema20"] < h4_f["ema50"]) else "FLAT"
    )
    h4_adx = h4_f.get("adx14", 0.0) if h4_f.get("available") else 0.0
    if d1_dir == "UP" and h4_dir == "UP" and h4_adx >= 18.0:
        regime = "TRENDING_UP"
    elif d1_dir == "DOWN" and h4_dir == "DOWN" and h4_adx >= 18.0:
        regime = "TRENDING_DOWN"
    elif h4_adx < 18.0:
        regime = "RANGING"
    else:
        regime = "MIXED_TRANSITION"

    ewma_vol, vol_pct = ewma_vol_percentile(bars_d1, 20)
    rounds = nearest_round_levels(symbol, mid) if mid > 0 else {}
    rounds["dist_nearest_major_atr"] = round(rounds.get("dist_nearest_major", 0.0) / ref_atr, 3) if rounds else 0.0
    sess = utc_session_info(ts_utc)
    spread_atr = spread / ref_atr if ref_atr > 0 else 0.0
    spread_hr_ratio = (spread / hourly_median_spread) if (hourly_median_spread and hourly_median_spread > 0) else 1.0

    return {
        "symbol": symbol,
        "bid": bid,
        "ask": ask,
        "mid": round(mid, 5),
        "spread": round(spread, 6),
        "spread_atr_h1": round(spread_atr, 4),
        "spread_hourly_ratio": round(spread_hr_ratio, 3),
        "atr_m15": round(atr_m15, 6),
        "atr_h1": round(atr_h1, 6),
        "atr_h4": round(atr_h4, 6),
        "atr_d1": round(atr_d1, 6),
        "ewma_vol_20d_ann": round(ewma_vol, 4),
        "vol_percentile_1y": round(vol_pct, 3),
        "high_vol_regime": vol_pct >= 0.90,
        "d1_trend": d1_dir,
        "h4_trend": h4_dir,
        "regime": regime,
        "round_levels": rounds,
        "session": sess,
        "H1": h1_f,
        "H4": h4_f,
        "D1": d1_f,
    }


# --------------------------------------------------------------------------------------------
# Deterministic Quantitative Candidate Engine (Neuro-Symbolic Layer 1)
# --------------------------------------------------------------------------------------------
def generate_quant_candidate(
    features: dict[str, Any],
    bars_h1: list[Bar],
    sl_atr_mult: float = 1.5,
    tp_atr_mult: float = 2.5,
) -> dict[str, Any]:
    """Evaluate evidence-backed deterministic setups on closed H1/H4/D1 bars.

    Returns a dict with:
      {"signal": "BUY"|"SELL"|"NONE", "strategy": str, "sl": float, "tp": float,
       "risk_scale": float, "reason": str, "confluence_score": int}
    """
    none_res = {
        "signal": "NONE",
        "strategy": "none",
        "sl": 0.0,
        "tp": 0.0,
        "risk_scale": 1.0,
        "reason": "no deterministic setup triggered",
        "confluence_score": 0,
    }
    h1 = features.get("H1", {})
    if not h1.get("available") or len(bars_h1) < 25:
        return none_res

    sess = features.get("session", {})
    if sess.get("session") == "WEEKEND_CLOSED" or sess.get("in_fix_window") or sess.get("in_rollover_or_tokyo_open") or sess.get("is_friday_late"):
        return {**none_res, "reason": f"microstructure blackout ({sess.get('session')})"}

    atr = float(features.get("atr_h1") or 0.0)
    if atr <= 0:
        return none_res

    bid = float(features["bid"])
    ask = float(features["ask"])
    regime = features["regime"]
    vol_scale = 0.5 if features.get("high_vol_regime") else 1.0
    last = bars_h1[-1]
    prev = bars_h1[-2]

    # --- Setup 1: trend_pullback_v3 (D1/H4 trend + H1 EMA pullback + rejection close)
    if regime == "TRENDING_UP":
        near_ema = abs(h1["dist_ema20_atr"]) <= 0.75 or abs(h1["dist_ema50_atr"]) <= 0.75
        rsi_ok = 35.0 <= h1["rsi14"] <= 62.0
        bullish_trigger = (last.close > last.open and h1["last_bar_body_ratio"] >= 0.25) or (
            h1["lower_wick_ratio"] >= 0.45 and last.close > prev.low
        )
        above_e50 = h1["dist_ema50_atr"] >= -0.60
        if near_ema and rsi_ok and bullish_trigger and above_e50:
            entry = ask
            sl = min(entry - sl_atr_mult * atr, min(last.low, prev.low) - 0.25 * atr)
            sl = max(sl, entry - 2.5 * atr)
            tp = entry + tp_atr_mult * atr
            return {
                "signal": "BUY",
                "strategy": "trend_pullback_v3",
                "sl": round(sl, 5),
                "tp": round(tp, 5),
                "risk_scale": vol_scale,
                "reason": f"D1/H4 TRENDING_UP + H1 EMA pullback (dist20={h1['dist_ema20_atr']:+.2f} ATR, RSI={h1['rsi14']:.0f})",
                "confluence_score": 3,
            }

    if regime == "TRENDING_DOWN":
        near_ema = abs(h1["dist_ema20_atr"]) <= 0.75 or abs(h1["dist_ema50_atr"]) <= 0.75
        rsi_ok = 38.0 <= h1["rsi14"] <= 65.0
        bearish_trigger = (last.close < last.open and h1["last_bar_body_ratio"] <= -0.25) or (
            h1["upper_wick_ratio"] >= 0.45 and last.close < prev.high
        )
        below_e50 = h1["dist_ema50_atr"] <= 0.60
        if near_ema and rsi_ok and bearish_trigger and below_e50:
            entry = bid
            sl = max(entry + sl_atr_mult * atr, max(last.high, prev.high) + 0.25 * atr)
            sl = min(sl, entry + 2.5 * atr)
            tp = entry - tp_atr_mult * atr
            return {
                "signal": "SELL",
                "strategy": "trend_pullback_v3",
                "sl": round(sl, 5),
                "tp": round(tp, 5),
                "risk_scale": vol_scale,
                "reason": f"D1/H4 TRENDING_DOWN + H1 EMA pullback (dist20={h1['dist_ema20_atr']:+.2f} ATR, RSI={h1['rsi14']:.0f})",
                "confluence_score": 3,
            }

    # --- Setup 2: osler_round_level_v3 (stop-cluster breakout continuation OR ranging first-touch fade)
    rounds = features.get("round_levels", {})
    step = float(rounds.get("major_step") or 0.0)
    if step > 0:
        # Check decisive breakout across major 00 round number in D1 trend direction
        lvl_up = math.floor(prev.close / step) * step + step
        if (
            features["d1_trend"] == "UP"
            and prev.close < lvl_up
            and last.close > lvl_up + 0.15 * atr
            and h1["last_bar_body_ratio"] >= 0.40
        ):
            entry = ask
            sl = max(entry - 2.0 * atr, min(lvl_up - 0.5 * atr, entry - 1.25 * atr))
            tp = entry + 2.5 * atr
            return {
                "signal": "BUY",
                "strategy": "osler_round_level_v3",
                "sl": round(sl, 5),
                "tp": round(tp, 5),
                "risk_scale": vol_scale,
                "reason": f"Decisive H1 breakout above Osler round level {lvl_up:.5f} aligned with D1 UP trend",
                "confluence_score": 3,
            }
        lvl_dn = math.ceil(prev.close / step) * step - step
        if (
            features["d1_trend"] == "DOWN"
            and prev.close > lvl_dn
            and last.close < lvl_dn - 0.15 * atr
            and h1["last_bar_body_ratio"] <= -0.40
        ):
            entry = bid
            sl = min(entry + 2.0 * atr, max(lvl_dn + 0.5 * atr, entry + 1.25 * atr))
            tp = entry - 2.5 * atr
            return {
                "signal": "SELL",
                "strategy": "osler_round_level_v3",
                "sl": round(sl, 5),
                "tp": round(tp, 5),
                "risk_scale": vol_scale,
                "reason": f"Decisive H1 breakdown below Osler round level {lvl_dn:.5f} aligned with D1 DOWN trend",
                "confluence_score": 3,
            }

        # Ranging first-touch rejection at major 00 round number
        if regime == "RANGING":
            near_res = rounds.get("major_above", 0.0)
            if (
                near_res > 0
                and last.high >= near_res - 0.10 * atr
                and last.close < near_res - 0.15 * atr
                and h1["upper_wick_ratio"] >= 0.45
                and all(b.high < near_res - 0.05 * atr for b in bars_h1[-15:-1])
            ):
                entry = bid
                sl = max(entry + 1.0 * atr, last.high + 0.25 * atr)
                tp = entry - 1.8 * atr
                return {
                    "signal": "SELL",
                    "strategy": "osler_round_level_v3",
                    "sl": round(sl, 5),
                    "tp": round(tp, 5),
                    "risk_scale": vol_scale * 0.75,
                    "reason": f"Ranging first-touch rejection at Osler round resistance {near_res:.5f}",
                    "confluence_score": 2,
                }
            near_sup = rounds.get("major_below", 0.0)
            if (
                near_sup > 0
                and last.low <= near_sup + 0.10 * atr
                and last.close > near_sup + 0.15 * atr
                and h1["lower_wick_ratio"] >= 0.45
                and all(b.low > near_sup + 0.05 * atr for b in bars_h1[-15:-1])
            ):
                entry = ask
                sl = min(entry - 1.0 * atr, last.low - 0.25 * atr)
                tp = entry + 1.8 * atr
                return {
                    "signal": "BUY",
                    "strategy": "osler_round_level_v3",
                    "sl": round(sl, 5),
                    "tp": round(tp, 5),
                    "risk_scale": vol_scale * 0.75,
                    "reason": f"Ranging first-touch bounce at Osler round support {near_sup:.5f}",
                    "confluence_score": 2,
                }

    return none_res


# --------------------------------------------------------------------------------------------
# Null Baselines (graded identically in the forward ledger)
# --------------------------------------------------------------------------------------------
def compute_null_baselines(req_id: str, features: dict[str, Any]) -> dict[str, str]:
    """Return deterministic benchmark actions for scientific evaluation."""
    d1 = features.get("d1_trend", "FLAT")
    d1_sig = "BUY" if d1 == "UP" else ("SELL" if d1 == "DOWN" else "HOLD")
    digest = hashlib.sha256(f"null_random:{req_id}".encode("utf-8")).digest()
    bucket = digest[0] % 3  # ~33% BUY, 33% SELL, 33% HOLD
    rand_sig = ("BUY", "SELL", "HOLD")[bucket]
    return {
        "null_d1_trend": d1_sig,
        "null_random": rand_sig,
        "null_flat": "HOLD",
    }


def format_features_for_prompt(features: dict[str, Any], candidate: dict[str, Any] | None = None) -> str:
    """Compact, unambiguous numeric briefing (no scoreboard, no open positions, no anchoring)."""
    h1, h4, d1 = features.get("H1", {}), features.get("H4", {}), features.get("D1", {})
    rl = features.get("round_levels", {})
    s = features.get("session", {})
    lines = [
        f"INSTRUMENT: {features['symbol']} | UTC: {s.get('utc_iso', '?')} | SESSION: {s.get('session', '?')}",
        f"QUOTES: BID={features['bid']}  ASK={features['ask']}  SPREAD={features['spread']} "
        f"({features['spread_atr_h1']:.3f}x ATR_H1, {features['spread_hourly_ratio']:.2f}x hr-median)",
        f"VOLATILITY: ATR(14) M15={features['atr_m15']} H1={features['atr_h1']} H4={features['atr_h4']} "
        f"D1={features['atr_d1']} | 20d EWMA AnnVol={features['ewma_vol_20d_ann']*100:.1f}% "
        f"(1y pct={features['vol_percentile_1y']*100:.0f}%{' HIGH-VOL' if features['high_vol_regime'] else ''})",
        f"REGIME: {features['regime']} (D1={features['d1_trend']}, H4={features['h4_trend']})",
        f"ROUND LEVELS (Osler): below={rl.get('major_below')} | above={rl.get('major_above')} "
        f"| nearest={rl.get('nearest_major')} ({rl.get('dist_nearest_major_atr', 0):.2f} ATR_H1 away)",
    ]
    for label, tf in (("D1", d1), ("H4", h4), ("H1", h1)):
        if tf.get("available"):
            lines.append(
                f"{label}: C={tf['close']} | EMA20={tf['ema20']}({tf['dist_ema20_atr']:+.2f} ATR) "
                f"EMA50={tf['ema50']}({tf['dist_ema50_atr']:+.2f} ATR) EMA200={tf['ema200']} | "
                f"Slope20={tf['ema20_slope_atr']:+.2f} | RSI14={tf['rsi14']:.1f} | "
                f"ADX14={tf['adx14']:.1f} (+DI {tf['plus_di']:.1f}/-DI {tf['minus_di']:.1f}) | "
                f"20-bar Hi/Lo={tf['swing_high_20']}/{tf['swing_low_20']} | "
                f"Body={tf['last_bar_body_ratio']:+.2f} UWick={tf['upper_wick_ratio']:.2f} LWick={tf['lower_wick_ratio']:.2f}"
            )
    if candidate and candidate.get("signal") in ("BUY", "SELL"):
        lines.append(
            f"\nQUANT CANDIDATE SETUP (to judge — APPROVE, HALF_SIZE, or VETO):\n"
            f"  SIDE={candidate['signal']}  STRATEGY={candidate['strategy']}  "
            f"SL={candidate['sl']}  TP={candidate['tp']}\n"
            f"  TRIGGER={candidate['reason']}"
        )
    else:
        lines.append("\nQUANT CANDIDATE SETUP: NONE (no deterministic trigger on this bar).")
    return "\n".join(lines)
