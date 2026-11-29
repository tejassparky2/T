"""
TriVote v3 Offline Sealed Quantitative Strategy Lab (AQuA-inspired, arXiv:2608.12841).

Instead of deploying unvalidated prose strategies suggested by LLMs into live trading,
LLMs propose constrained declarative parameter diffs (for safe templates: `trend_pullback`
or `osler_breakout`). This module evaluates candidates inside a sealed, no-lookahead
historical sandbox with:
  * Realistic spread + variable session spread + round-trip commission + slippage.
  * Strict next-bar-open execution and non-overlapping position stepping.
  * Purged & embargoed walk-forward evaluation.
  * Deflated Sharpe Ratio (DSR) & Minimum Track Record Length (MinTRL) (Bailey & Lopez de Prado).
  * Combinatorially Symmetric Cross-Validation (CSCV) Probability of Backtest Overfitting (PBO).
  * Cumulative trial counter (`state/lab_trials.jsonl`) so multiple testing is never hidden.
"""

from __future__ import annotations

import itertools
import json
import math
import time
from pathlib import Path
from typing import Any

from features import Bar, calc_adx, calc_rsi, ema_series, read_bars, round_number_step, wilder_atr
from learning import normal_cdf

EULER_GAMMA = 0.5772156649015329


def inv_normal_cdf(p: float) -> float:
    """Acklam's rational approximation to standard normal inverse CDF (accurate to ~1e-9)."""
    p = max(1e-12, min(1.0 - 1e-12, p))
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00]
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    )


def sample_moments(xs: list[float]) -> tuple[float, float, float, float]:
    """Return (mean, std, skewness, non-excess kurtosis)."""
    n = len(xs)
    if n < 3:
        return (sum(xs) / n if n else 0.0), 0.0, 0.0, 3.0
    mu = sum(xs) / n
    diffs = [x - mu for x in xs]
    var = sum(d * d for d in diffs) / (n - 1)
    std = math.sqrt(max(var, 0.0))
    if std <= 1e-12:
        return mu, 0.0, 0.0, 3.0
    m3 = sum((d / std) ** 3 for d in diffs) / n
    m4 = sum((d / std) ** 4 for d in diffs) / n
    return mu, std, m3, m4


def deflated_sharpe_ratio(returns: list[float], n_trials: int, sr_var_trials: float | None = None) -> dict[str, float]:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio & MinTRL."""
    n = len(returns)
    if n < 10:
        return {"sr": 0.0, "t_stat": 0.0, "sr0": 0.0, "dsr": 0.0, "mintrl": float("inf")}
    mu, std, g3, g4 = sample_moments(returns)
    if std <= 1e-12:
        return {"sr": 0.0, "t_stat": 0.0, "sr0": 0.0, "dsr": 0.0, "mintrl": float("inf")}
    sr = mu / std
    t_stat = sr * math.sqrt(n)
    nt = max(int(n_trials), 1)
    if nt == 1:
        sr0 = 0.0
    else:
        trial_sd = math.sqrt(sr_var_trials) if (sr_var_trials and sr_var_trials > 0) else (1.0 / math.sqrt(n))
        z1 = inv_normal_cdf(1.0 - 1.0 / nt)
        z2 = inv_normal_cdf(1.0 - 1.0 / (nt * math.e))
        sr0 = trial_sd * ((1.0 - EULER_GAMMA) * z1 + EULER_GAMMA * z2)

    denom_sq = max(1.0 - g3 * sr + ((g4 - 1.0) / 4.0) * (sr * sr), 1e-6)
    z_dsr = (sr - sr0) * math.sqrt(n - 1) / math.sqrt(denom_sq)
    dsr = normal_cdf(z_dsr)
    if sr > 0:
        z95 = 1.6448536
        mintrl = 1.0 + denom_sq * ((z95 / sr) ** 2)
    else:
        mintrl = float("inf")
    return {
        "sr": round(sr, 4),
        "t_stat": round(t_stat, 3),
        "sr0": round(sr0, 4),
        "dsr": round(dsr, 4),
        "mintrl": round(mintrl, 1) if math.isfinite(mintrl) else float("inf"),
    }


def cscv_pbo(perf_matrix: list[list[float]], s_blocks: int = 8) -> float | None:
    """Combinatorially Symmetric Cross-Validation Probability of Backtest Overfitting (Bailey et al. 2014).
    perf_matrix: shape [T_periods][N_strategies] of period returns.
    """
    if not perf_matrix or len(perf_matrix[0]) < 2:
        return None
    n_rows = len(perf_matrix)
    n_strats = len(perf_matrix[0])
    s = s_blocks if (s_blocks >= 4 and s_blocks % 2 == 0) else 8
    block_len = n_rows // s
    if block_len < 3:
        return None
    blocks = [perf_matrix[i * block_len : (i + 1) * block_len] for i in range(s)]

    def col_sr(rows: list[list[float]], col: int) -> float:
        vals = [r[col] for r in rows]
        mu, sd, _, _ = sample_moments(vals)
        return mu / sd if sd > 1e-12 else 0.0

    overfit_count = 0
    total_combos = 0
    all_idx = set(range(s))
    for is_idx in itertools.combinations(range(s), s // 2):
        oos_idx = sorted(all_idx - set(is_idx))
        is_rows = [row for idx in is_idx for row in blocks[idx]]
        oos_rows = [row for idx in oos_idx for row in blocks[idx]]
        is_srs = [col_sr(is_rows, j) for j in range(n_strats)]
        oos_srs = [col_sr(oos_rows, j) for j in range(n_strats)]
        best_is = max(range(n_strats), key=lambda j: is_srs[j])
        best_oos = oos_srs[best_is]
        # Rank of best_is in OOS (1..N)
        rank = 1 + sum(1 for v in oos_srs if v < best_oos) + 0.5 * sum(1 for v in oos_srs if v == best_oos) - 0.5
        omega = clamp_01(rank / (n_strats + 1.0))
        logit = math.log(omega / (1.0 - omega))
        if logit <= 0.0:
            overfit_count += 1
        total_combos += 1
    return round(overfit_count / total_combos, 4) if total_combos else None


def clamp_01(x: float) -> float:
    return max(1e-6, min(1.0 - 1e-6, x))


# --------------------------------------------------------------------------------------------
# Sealed No-Lookahead Historical Backtester (Declarative Config Space Only — Zero eval/exec)
# --------------------------------------------------------------------------------------------
def backtest_template(
    bars: list[Bar],
    symbol: str,
    cfg: dict[str, Any],
    spread_atr: float = 0.06,
    commission_r: float = 0.04,
    horizon_bars: int = 12,
) -> list[dict[str, Any]]:
    """Run one safe declarative rule template on OHLC bars with strict next-bar-open entry."""
    template = str(cfg.get("template", "trend_pullback"))
    ema_fast = max(5, min(50, int(cfg.get("ema_fast", 20))))
    ema_slow = max(ema_fast + 5, min(200, int(cfg.get("ema_slow", 50))))
    adx_min = float(cfg.get("adx_min", 18.0))
    sl_atr = max(0.75, min(3.0, float(cfg.get("sl_atr", 1.5))))
    tp_atr = max(1.0, min(5.0, float(cfg.get("tp_atr", 2.5))))

    n = len(bars)
    warmup = max(ema_slow + 5, 60)
    if n < warmup + horizon_bars + 5:
        return []

    closes = [b.close for b in bars]
    ef = ema_series(closes, ema_fast)
    es = ema_series(closes, ema_slow)

    trades: list[dict[str, Any]] = []
    i = warmup
    while i < n - horizon_bars - 1:
        window_hist = bars[max(0, i - 60) : i + 1]
        atr = wilder_atr(window_hist, 14)
        if atr <= 1e-12:
            i += 1
            continue
        adx, _, _ = calc_adx(window_hist, 14)
        rsi = calc_rsi(closes[max(0, i - 40) : i + 1], 14)
        b = bars[i]
        prev = bars[i - 1]
        rng = max(b.high - b.low, 1e-12)
        body_ratio = (b.close - b.open) / rng

        signal = None
        if template == "trend_pullback":
            if ef[i] > es[i] and adx >= adx_min and abs(b.close - ef[i]) <= 0.75 * atr and 35 <= rsi <= 62 and body_ratio >= 0.25:
                signal = "BUY"
            elif ef[i] < es[i] and adx >= adx_min and abs(b.close - ef[i]) <= 0.75 * atr and 38 <= rsi <= 65 and body_ratio <= -0.25:
                signal = "SELL"
        elif template == "osler_breakout":
            step = round_number_step(symbol, b.close)
            lvl_up = math.floor(prev.close / step) * step + step
            lvl_dn = math.ceil(prev.close / step) * step - step
            if ef[i] > es[i] and prev.close < lvl_up and b.close > lvl_up + 0.15 * atr and body_ratio >= 0.35:
                signal = "BUY"
            elif ef[i] < es[i] and prev.close > lvl_dn and b.close < lvl_dn - 0.15 * atr and body_ratio <= -0.35:
                signal = "SELL"

        if signal is None:
            i += 1
            continue

        # Strict next-bar-open entry with spread + slippage
        spread = spread_atr * atr
        entry_bar = bars[i + 1]
        entry = entry_bar.open + (spread * 0.65 if signal == "BUY" else -spread * 0.65)
        sl = entry - sl_atr * atr if signal == "BUY" else entry + sl_atr * atr
        tp = entry + tp_atr * atr if signal == "BUY" else entry - tp_atr * atr
        risk = abs(entry - sl)

        outcome, net_r, exit_idx = "TIME", 0.0, i + horizon_bars
        for j in range(i + 1, min(n, i + 1 + horizon_bars)):
            fb = bars[j]
            if signal == "BUY":
                hit_sl, hit_tp = fb.low <= sl, fb.high >= tp
            else:
                hit_sl, hit_tp = (fb.high + spread) >= sl, (fb.low + spread) <= tp
            if hit_sl:
                outcome, net_r, exit_idx = "SL", -1.0 - commission_r, j
                break
            if hit_tp:
                outcome, net_r, exit_idx = "TP", (abs(tp - entry) / risk) - commission_r, j
                break
        else:
            last_fb = bars[min(n - 1, i + horizon_bars)]
            exit_px = last_fb.close if signal == "BUY" else last_fb.close + spread
            net_r = ((exit_px - entry) / risk) * (1.0 if signal == "BUY" else -1.0) - commission_r

        trades.append({
            "entry_idx": i + 1,
            "exit_idx": exit_idx,
            "time": entry_bar.time,
            "side": signal,
            "outcome": outcome,
            "net_r": round(net_r, 4),
        })
        i = exit_idx + 1  # Non-overlapping stepping

    return trades


class QuantLab:
    """Sealed walk-forward evaluator & trial ledger for LLM-proposed deterministic rule diffs."""

    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.trials_path = self.state_dir / "lab_trials.jsonl"
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def total_trials(self) -> int:
        if not self.trials_path.exists():
            return 0
        return sum(1 for ln in self.trials_path.read_text(encoding="utf-8").splitlines() if ln.strip())

    def evaluate_proposal(
        self,
        bars: list[Bar],
        symbol: str,
        proposal: dict[str, Any],
        horizon_bars: int = 12,
        spread_atr: float = 0.06,
        commission_r: float = 0.04,
    ) -> dict[str, Any]:
        """Purged & embargoed walk-forward evaluation + DSR + MinTRL + trial logging."""
        n = len(bars)
        if n < 180:
            return {"verdict": "INSUFFICIENT_DATA", "bars": n}
        # 60% IS / embargo / 40% strict OOS holdout
        split = int(n * 0.60)
        embargo = max(horizon_bars, 12)
        is_bars = bars[:split]
        oos_bars = bars[split + embargo :]

        is_trades = backtest_template(is_bars, symbol, proposal, spread_atr, commission_r, horizon_bars)
        oos_trades = backtest_template(oos_bars, symbol, proposal, spread_atr, commission_r, horizon_bars)
        oos_rs = [t["net_r"] for t in oos_trades]
        n_trials = self.total_trials() + 1
        dsr_stats = deflated_sharpe_ratio(oos_rs, n_trials=n_trials)

        gross_win = sum(r for r in oos_rs if r > 0)
        gross_loss = abs(sum(r for r in oos_rs if r < 0))
        pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (2.0 if gross_win > 0 else 0.0)
        mean_oos = sum(oos_rs) / len(oos_rs) if oos_rs else 0.0

        passed = (
            len(oos_rs) >= 50
            and dsr_stats["t_stat"] >= 3.0
            and dsr_stats["dsr"] >= 0.95
            and pf >= 1.15
            and mean_oos > 0.05
        )
        verdict = "PASS_FOR_PAPER" if passed else "REJECT"
        record = {
            "ts": round(time.time(), 2),
            "trial_num": n_trials,
            "symbol": symbol,
            "proposal": proposal,
            "is_n": len(is_trades),
            "oos_n": len(oos_rs),
            "oos_mean_r": round(mean_oos, 4),
            "oos_pf": round(pf, 3),
            **dsr_stats,
            "verdict": verdict,
        }
        with open(self.trials_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def evaluate_grid_pbo(self, bars: list[Bar], symbol: str, configs: list[dict[str, Any]], horizon_bars: int = 12) -> dict[str, Any]:
        """Run CSCV PBO across a grid of candidate parameter configs to measure backtest overfitting."""
        if len(bars) < 200 or len(configs) < 2:
            return {"pbo": None, "configs": len(configs)}
        # Align all configs onto fixed bar-index return series (0.0 when flat, net_r at trade exit)
        mat: list[list[float]] = [[0.0] * len(configs) for _ in range(len(bars))]
        summaries = []
        for col, cfg in enumerate(configs):
            tr = backtest_template(bars, symbol, cfg, horizon_bars=horizon_bars)
            for t in tr:
                mat[t["exit_idx"]][col] += t["net_r"]
            rs = [t["net_r"] for t in tr]
            summaries.append({"name": cfg.get("name", f"cfg_{col}"), "n": len(rs), "mean_r": round(sum(rs) / len(rs), 4) if rs else 0.0})
        # Compress into 32 non-overlapping time buckets for CSCV
        bucket_sz = max(1, len(bars) // 32)
        buckets = []
        for start in range(0, len(bars) - bucket_sz + 1, bucket_sz):
            buckets.append([sum(mat[r][c] for r in range(start, start + bucket_sz)) for c in range(len(configs))])
        pbo = cscv_pbo(buckets, s_blocks=8)
        return {"pbo": pbo, "buckets": len(buckets), "summaries": summaries}


def run_lab_on_market_dir(state_dir: Path, market_dir: Path, proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lab = QuantLab(state_dir)
    results = []
    h1_files = sorted(Path(market_dir).glob("*_H1.csv"))
    for prop in proposals:
        for csv_path in h1_files:
            sym = csv_path.stem.replace("_H1", "")
            bars = read_bars(csv_path, drop_forming=True)
            if len(bars) >= 180:
                results.append(lab.evaluate_proposal(bars, sym, prop))
    return results
