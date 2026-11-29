"""
TriVote v3 Proper Forward Ledger & Statistical Evaluation Engine.

Key upgrades over v2 (grounded in proper scoring theory, overlap statistics, and live evidence):
  * Tamper-evident SHA-256 hash-chained ledger with O(1) incremental in-memory updates
    (verified once at startup; eliminates v2's O(N^2) full-file replay on every append).
  * Proper dual-stream scoring:
      - Decision stream: HOLD = 0.0; BUY/SELL = net_R - tau (deducting spread + commission + slippage).
        Removes v2's improper confidence multiplier R*(0.5+c/200), perverse HOLD penalty, LEAN trade,
        and timer-driven drought mode.
      - Information stream (every call incl. HOLD): 3-way multi-class Brier Skill Score on
        (p_up, p_down, p_neither) for hitting +k*ATR vs -k*ATR first within the horizon, plus ECE
        and Murphy REL/RES/UNC decomposition.
      - Daily bias stream (separate): proper Brier skill 0.30 * (1 - 4*(p_up - y)^2), with broker
        symbol suffix resolution (fixes v2 silent drop on .m/.pro brokers).
      - Reliability stream (separate): API/CLI errors, 429s, timeouts, invalid schemas are abstentions,
        NEVER -0.20 forecasting penalties.
  * Exact M1 answer/fill-timestamp grading (no intra-bar lookahead; ties resolved at 1-min resolution)
    + EA live fill write-back reconciliation (graded == traded).
  * Episode & USD-cluster deduplication (n_eff); strategies credited ONCE per independent episode.
  * Model-version partitioning keyed by exact runtime model_id.
  * Equal weights live (eliminating weight-estimation noise); Sleeping-Experts Fixed-Share Hedge
    and Bayesian Shrinkage (k=120 on n_eff) tracked in shadow.
  * Risk multiplier capped at [0.5, 1.0] downward-only (upsizing disabled until n_eff >= 200 & P(mu>0) >= 0.95).
  * CUSUM + ADWIN sequential drift detectors & skeptical-prior Bayesian promotion with BHY FDR.
  * Built-in scientific validation: null baselines, Veto Alpha, within-bar cross-symbol permutation
    test, day-block bootstrap 95% CI, pairwise error correlation, and directional bias skew.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any

from features import Bar, classify_usd_sign, read_bars

# --------------------------------------------------------------------------------------------
# Evidence-triaged strategy library (active vs experimental zero-weight vs retired)
# --------------------------------------------------------------------------------------------
SEED_STRATEGIES: dict[str, dict[str, str]] = {
    "trend_pullback_v3": {
        "status": "active",
        "desc": "D1/H4 aligned trend (ADX>=18) + H1 pullback to 20/50 EMA with directional rejection.",
    },
    "osler_round_level_v3": {
        "status": "active",
        "desc": "Osler round-number (00) breakout continuation in D1 trend OR ranging first-touch rejection.",
    },
    "fundamental_macro_v3": {
        "status": "active",
        "desc": "Central-bank policy divergence, macro data regime, or risk sentiment confirmed by H4/D1 structure.",
    },
    # Unproven strategies kept in experimental/probation (zero live sizing bonus until n_eff >= 30 & P>0.95)
    "liquidity_sweep": {
        "status": "probation",
        "desc": "[EXPERIMENTAL] Sweep of prior swing high/low closing back inside. Zero weight until OOS proven.",
    },
    "session_breakout": {
        "status": "probation",
        "desc": "[EXPERIMENTAL] London/NY open breakout of Asian range. Zero weight until OOS proven.",
    },
    "range_reversion": {
        "status": "probation",
        "desc": "[EXPERIMENTAL] Fade H4 sideways range extremes. Zero weight until OOS proven.",
    },
    "momentum_divergence": {
        "status": "probation",
        "desc": "[EXPERIMENTAL] H1 RSI divergence at key level. Zero weight until OOS proven.",
    },
    # Deprecated by microstructure evidence (Chaboud et al., Fed IFDP 823: price discovery completes in 0-2 min)
    "news_momentum": {
        "status": "retired",
        "desc": "[RETIRED] Post-release continuation; unviable at H1/M15 latency after 0-2 min price jump.",
    },
}

DEFAULT_LEARNING: dict[str, Any] = {
    "mode": "hybrid_judge",          # "hybrid_judge" (recommended v3) or "direct_vote"
    "decision_tf_seconds": 3600,     # H1 default (3600s); H4 = 14400s
    "horizon_bars": 12,              # 12 H1 bars = 12 hours (or 4 H4 bars = 16h)
    "barrier_atr": 1.5,              # ±k*ATR barrier for 3-way Brier probability scoring
    "decision_hurdle_tau": 0.04,     # required net-R margin above HOLD=0.0
    "commission_r_default": 0.04,    # default round-trip commission + slippage in R if fill unavailable
    "min_votes": 2,                  # >=2 active non-errored AIs must agree (or not veto)
    "cluster_rho": 0.70,             # assumed cross-pair USD correlation for effective sample size
    "prior_tau_r": 0.10,             # skeptical prior std dev of true edge (k = sigma^2 / tau^2 ~ 120)
    "hedge_eta": 0.07,               # shadow sleeping-experts Hedge learning rate
    "hedge_alpha": 0.008,            # shadow fixed-share floor (prevents weight death, enables recovery)
    "probation_min_neff": 30,        # min independent episodes to evaluate probation
    "probation_prob_thresh": 0.95,   # P(mu > 0 | data) required to promote
    "cusum_h_sigma": 25.0,           # CUSUM retirement threshold in multiples of sigma_R (~30 for b=1.5)
    "adwin_delta": 0.01,             # ADWIN significance bound
    "bench_min_neff": 100,           # min n_eff before a hard bench alarm fires
    "bench_mu_thresh": -0.05,        # bench alarm if P(mu < -0.05) >= 0.95
    "max_risk_mult": 1.0,            # downward-only cap [0.5, 1.0] until proven edge
    "allow_upsize": False,           # only allow >1.0 (up to 1.25) at n_eff >= 200 & P(mu>0) >= 0.95
    "max_strategies": 14,
    "bias_points": 0.30,
    "fdr_alpha": 0.10,
}

STRAT_NAME_RE = re.compile(r"[^a-z0-9_]+")


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def strat_name(s: str) -> str:
    return STRAT_NAME_RE.sub("_", (s or "").strip().lower().replace(" ", "_").replace("-", "_")).strip("_")[:32]


def norm_symbol(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def file_key(sym: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", sym)


def normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


# --------------------------------------------------------------------------------------------
# Tamper-evident hash-chained ledger
# --------------------------------------------------------------------------------------------
class LedgerTampered(Exception):
    pass


class Ledger:
    """Append-only JSONL ledger; every line commits SHA-256(prev_hash + canonical_entry)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: list[dict[str, Any]] = []
        self.last_hash = "0" * 64
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self._load()

    @staticmethod
    def _digest(prev: str, entry: dict[str, Any]) -> str:
        payload = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()

    def _load(self):
        prev = "0" * 64
        with open(self.path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    raise LedgerTampered(f"ledger line {n} is not valid JSON")
                if set(rec.keys()) != {"e", "prev", "h"} or rec.get("prev") != prev or self._digest(prev, rec.get("e", {})) != rec.get("h"):
                    raise LedgerTampered(f"ledger hash chain broken at line {n} ({self.path})")
                prev = rec["h"]
                self.entries.append(rec["e"])
        self.last_hash = prev

    def append(self, kind: str, **data) -> dict[str, Any]:
        entry = {"t": kind, "ts": round(time.time(), 3), **data}
        h = self._digest(self.last_hash, entry)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"e": entry, "prev": self.last_hash, "h": h}, ensure_ascii=False) + "\n")
        self.last_hash = h
        self.entries.append(entry)
        return entry


# --------------------------------------------------------------------------------------------
# Virtual trade simulation & 3-way barrier outcome (M1 answer-time resolution)
# --------------------------------------------------------------------------------------------
def normalize_levels(
    direction: str,
    entry: float,
    sl: float,
    tp: float,
    atr: float,
    sl_atr: float = 1.5,
    tp_atr: float = 2.5,
) -> tuple[float, float]:
    """Clamp SL/TP into sane ATR bounds so no model can game R with a tiny stop."""
    if atr <= 0:
        atr = abs(entry) * 0.001 or 0.0001
    sign = 1 if direction == "BUY" else -1
    d_sl = (entry - sl) * sign if sl else 0.0
    d_tp = (tp - entry) * sign if tp else 0.0
    if not (0.5 * atr <= d_sl <= 3.0 * atr):
        d_sl = sl_atr * atr
    if not (0.5 * atr <= d_tp <= 6.0 * atr):
        d_tp = tp_atr * atr
    return entry - sign * d_sl, entry + sign * d_tp


def simulate_trade(
    direction: str,
    entry: float,
    sl: float,
    tp: float,
    bars: list[Bar],
    spread: float,
    end_time: int,
    commission_r: float = 0.0,
) -> tuple[str, float, bool] | None:
    """Simulate a trade on closed bid bars strictly after entry until `end_time`.
    BUY exits on bid; SELL exits on ask (= bid + spread).
    Returns (outcome, net_R, ambiguous_bar) or None if horizon hasn't closed yet.
    """
    risk = abs(entry - sl)
    if risk <= 0 or not bars:
        return None
    last_bar: Bar | None = None
    for b in bars:
        if b.time > end_time:
            break
        last_bar = b
        if direction == "BUY":
            hit_sl, hit_tp = b.low <= sl, b.high >= tp
        else:
            hit_sl, hit_tp = (b.high + spread) >= sl, (b.low + spread) <= tp
        if hit_sl and hit_tp:
            return "SL", round(-1.0 - commission_r, 4), True
        if hit_sl:
            return "SL", round(-1.0 - commission_r, 4), False
        if hit_tp:
            gross_r = abs(tp - entry) / risk
            return "TP", round(gross_r - commission_r, 4), False
    # Check whether enough time has elapsed to close at horizon
    if last_bar is not None and bars[-1].time >= end_time:
        exit_px = last_bar.close if direction == "BUY" else last_bar.close + spread
        gross_r = ((exit_px - entry) / risk) * (1.0 if direction == "BUY" else -1.0)
        return "TIME", round(gross_r - commission_r, 4), False
    return None


def three_way_barrier_outcome(
    entry_mid: float,
    atr: float,
    barrier_atr: float,
    bars: list[Bar],
    end_time: int,
) -> str | None:
    """Evaluate mutually exclusive barrier event over [start, end_time]:
    'UP_FIRST' (+k*ATR hit first), 'DOWN_FIRST' (-k*ATR hit first), or 'NEITHER'.
    Returns None if the horizon has not yet finished and no barrier was hit.
    """
    if atr <= 0 or not bars:
        return None
    up_lvl = entry_mid + barrier_atr * atr
    dn_lvl = entry_mid - barrier_atr * atr
    for b in bars:
        if b.time > end_time:
            break
        hit_up = b.high >= up_lvl
        hit_dn = b.low <= dn_lvl
        if hit_up and hit_dn:
            return "UP_FIRST" if b.close >= entry_mid else "DOWN_FIRST"
        if hit_up:
            return "UP_FIRST"
        if hit_dn:
            return "DOWN_FIRST"
    if bars[-1].time >= end_time:
        return "NEITHER"
    return None


# --------------------------------------------------------------------------------------------
# Sequential Drift Detectors: CUSUM & ADWIN (Bifet & Gavalda 2006)
# --------------------------------------------------------------------------------------------
def cusum_alarm(returns: list[float], k_ref: float = 0.0, h_sigma: float = 25.0) -> dict[str, Any]:
    """One-sided downward CUSUM on independent episode returns (detects edge collapse)."""
    if len(returns) < 10:
        return {"alarm": False, "g": 0.0, "h": 30.0, "n": len(returns)}
    mean = sum(returns) / len(returns)
    var = sum((x - mean) ** 2 for x in returns) / max(len(returns) - 1, 1)
    sigma = max(math.sqrt(var), 0.5)
    h = h_sigma * sigma
    g = 0.0
    max_g = 0.0
    for x in returns:
        g = max(0.0, g + (k_ref - x))
        if g > max_g:
            max_g = g
    return {"alarm": g > h, "g": round(g, 3), "max_g": round(max_g, 3), "h": round(h, 2), "n": len(returns)}


def adwin_detect(values_01: list[float], delta: float = 0.01, min_sub: int = 12) -> dict[str, Any]:
    """ADWIN drift detector on [0, 1]-bounded stream (returns whether significant downward shift occurred)."""
    n = len(values_01)
    if n < min_sub * 2:
        return {"drift": False, "delta_mean": 0.0, "split": 0, "n": n}
    prefix = [0.0]
    for v in values_01:
        prefix.append(prefix[-1] + clamp(v, 0.0, 1.0))
    total = prefix[-1]
    best = {"drift": False, "delta_mean": 0.0, "split": 0, "n": n}
    delta_prime = delta / max(n, 1)
    log_term = math.log(4.0 / max(delta_prime, 1e-12))
    for i in range(min_sub, n - min_sub + 1):
        n0, n1 = i, n - i
        m = 1.0 / (1.0 / n0 + 1.0 / n1)
        eps = math.sqrt((1.0 / (2.0 * m)) * log_term)
        mu0 = prefix[i] / n0
        mu1 = (total - prefix[i]) / n1
        drop = mu0 - mu1  # positive means recent sub-window worsened
        if drop > eps and drop > best["delta_mean"]:
            best = {"drift": True, "delta_mean": round(drop, 4), "eps": round(eps, 4), "split": i, "n": n}
    return best


def bhy_fdr_adjusted(p_values: dict[str, float], total_trials: int | None = None) -> dict[str, float]:
    """Benjamini-Hochberg-Yekutieli (BHY) FDR adjustment valid under arbitrary dependence (HLZ 2016)."""
    if not p_values:
        return {}
    m = max(len(p_values), int(total_trials or len(p_values)))
    c_m = sum(1.0 / i for i in range(1, m + 1))
    ordered = sorted(p_values.items(), key=lambda kv: kv[1])
    raw_adj: list[tuple[str, float]] = []
    for rank, (name, p) in enumerate(ordered, 1):
        raw_adj.append((name, min(1.0, p * m * c_m / rank)))
    # Enforce monotonicity from largest rank downward
    out: dict[str, float] = {}
    running_min = 1.0
    for name, q in reversed(raw_adj):
        running_min = min(running_min, q)
        out[name] = round(running_min, 5)
    return out


# --------------------------------------------------------------------------------------------
# Incremental Brain (O(1) per append; single source of truth from hash-chained ledger)
# --------------------------------------------------------------------------------------------
class Brain:
    def __init__(self, state_dir: Path, ai_names: list[str], cfg: dict | None = None):
        self.state_dir = Path(state_dir)
        self.cfg = {**DEFAULT_LEARNING, **(cfg or {})}
        self.ais = list(ai_names)
        self.ledger = Ledger(self.state_dir / "ledger.jsonl")

        # Incremental state structures (rebuilt once at startup, updated O(1) on append)
        self._init_state()
        for e in self.ledger.entries:
            self._apply_entry(e)

        if not self._strategies:
            for name, meta in SEED_STRATEGIES.items():
                self._append(
                    "strategy",
                    name=name,
                    action="add",
                    status=meta["status"],
                    desc=meta["desc"],
                    by="seed_v3",
                )

    def _init_state(self):
        self._ai: dict[str, dict[str, Any]] = {}
        self._model_stats: dict[str, dict[str, Any]] = {}      # key: "provider::model_id"
        self._current_model: dict[str, str] = {}
        self._hedge_weights: dict[str, float] = {a: 1.0 / max(len(self.ais), 1) for a in self.ais}
        for a in self.ais:
            self._ensure_ai(a)
        self._strategies: dict[str, dict[str, Any]] = {}
        self._total_strategies_tried: int = 0
        self._preds: dict[str, dict[str, Any]] = {}
        self._pending: dict[str, dict[str, Any]] = {}
        self._fills: dict[str, dict[str, Any]] = {}            # req_id -> fill dict
        self._biases: dict[str, dict[str, Any]] = {}
        self._pending_bias: dict[str, dict[str, Any]] = {}
        self._decisions: list[dict[str, Any]] = []
        self._ab_records: dict[str, dict[str, Any]] = {}       # id -> shadow comparison record
        self._pending_ab: dict[str, dict[str, Any]] = {}
        self._baselines: dict[str, dict[str, Any]] = {}        # id -> null baseline prediction
        self._pending_baselines: dict[str, dict[str, Any]] = {}
        self._baseline_returns: dict[str, list[dict[str, Any]]] = {
            "null_d1_trend": [], "null_random": [], "null_flat": [],
            "quant_only": [], "hybrid_judge": [], "direct_vote": [],
        }
        self._barrier_counts: dict[str, float] = {"UP_FIRST": 5.0, "DOWN_FIRST": 5.0, "NEITHER": 5.0}
        self._clim_seen_reqs: set[str] = set()
        self._episode_until: dict[tuple, int] = {}             # dedup key -> episode end unix ts
        self._cluster_windows: dict[tuple[str, int, int], int] = {} # (ai, window_bucket, usd_sign) -> count
        self._strategy_ep_credited: set[tuple[str, str, int]] = set()
        self._watchlist: list[str] | None = None
        self._last_research: str = ""

    def _ensure_ai(self, name: str) -> dict[str, Any]:
        if name not in self._ai:
            self._ai[name] = {
                "decision_pts": [],        # net_R - tau on traded episodes (HOLD=0)
                "episode_r": [],           # independent episode net_R (for CUSUM/ADWIN/CI)
                "episode_w": [],           # effective cluster weight per episode
                "all_call_r": [],          # per-call metadata (ts, symbol, dir, net_R, day, req)
                "brier_scores": [],        # multi-class Brier score per resolved call
                "brier_skills": [],        # BSS per resolved call
                "brier_pairs": [],         # (p_up, y_up) for ECE & Murphy decomposition
                "bias_pts": [],            # separate daily macro bias stream
                "trades": 0,
                "holds": 0,
                "wins": 0,
                "buys": 0,
                "sells": 0,
                "realized_ups": 0,
                "realized_downs": 0,
                "ambiguous": 0,
                "errors": 0,
                "ok_calls": 0,
                "total_decision_pts": 0.0,
                "calls": [],               # (pred, grade)
            }
            if name not in self._hedge_weights:
                self._hedge_weights[name] = 1.0 / max(len(self._ai), 1)
                self._renorm_hedge()
        return self._ai[name]

    def _renorm_hedge(self):
        s = sum(self._hedge_weights.values())
        if s > 0:
            for k in self._hedge_weights:
                self._hedge_weights[k] /= s

    def _append(self, kind: str, **data) -> dict[str, Any]:
        e = self.ledger.append(kind, **data)
        self._apply_entry(e)
        return e

    # ---------------------------------------------------------------- incremental state reducer
    def _apply_entry(self, e: dict[str, Any]):
        t = e.get("t")
        if t == "strategy":
            name = e["name"]
            is_new = name not in self._strategies
            s = self._strategies.setdefault(name, {"samples": [], "weights": [], "since": e["ts"], "desc": "", "by": ""})
            if e.get("action") in ("add", "revive"):
                if is_new:
                    self._total_strategies_tried += 1
                s.update(
                    status=e.get("status", "probation"),
                    desc=e.get("desc", s["desc"]),
                    by=e.get("by", ""),
                    since=e["ts"],
                    samples=[],
                    weights=[],
                )
            else:
                s["status"] = e.get("status", s.get("status"))

        elif t in ("prediction", "prediction_v3"):
            pid = e["id"]
            self._preds[pid] = dict(e)
            if e.get("decision") != "ERROR":
                self._pending[pid] = self._preds[pid]
                ai = self._ensure_ai(e["ai"])
                ai["ok_calls"] += 1
                mid = e.get("model_id", "legacy")
                self._current_model[e["ai"]] = mid

        elif t == "error_event":
            ai = self._ensure_ai(e["ai"])
            ai["errors"] += 1

        elif t == "fill":
            self._fills[e["req"]] = dict(e)

        elif t in ("grade", "grade_v3"):
            pid = e["id"]
            p = self._preds.get(pid)
            if not p:
                return
            p["graded"] = e
            self._pending.pop(pid, None)
            name = p["ai"]
            ai = self._ensure_ai(name)
            dec = p.get("decision", "HOLD")
            ai["calls"].append((p, e))

            # Separate model_id partitioned stats
            mkey = f"{name}::{p.get('model_id', 'legacy')}"
            ms = self._model_stats.setdefault(mkey, {"n_eff": 0.0, "sum_r": 0.0, "brier_skills": [], "trades": 0, "calls": 0})
            ms["calls"] += 1

            # Update 3-way Brier information stream (graded on ALL calls incl. HOLD)
            if "brier" in e and e["brier"] is not None:
                ai["brier_scores"].append(float(e["brier"]))
                ai["brier_skills"].append(float(e.get("brier_skill", 0.0)))
                ms["brier_skills"].append(float(e.get("brier_skill", 0.0)))
                b_out = e.get("barrier_outcome")
                if b_out in self._barrier_counts:
                    # Only count unique request once for climatology base rates
                    if not e.get("clim_counted_dup"):
                        self._barrier_counts[b_out] += 1.0
                        if p.get("req"):
                            self._clim_seen_reqs.add(p["req"])
                if b_out in ("UP_FIRST", "DOWN_FIRST", "NEITHER"):
                    ai["brier_pairs"].append((float(p.get("p_up", 0.33)), 1.0 if b_out == "UP_FIRST" else 0.0))
                if b_out == "UP_FIRST":
                    ai["realized_ups"] += 1
                elif b_out == "DOWN_FIRST":
                    ai["realized_downs"] += 1

            if dec in ("BUY", "SELL"):
                net_r = float(e.get("net_r", e.get("r", 0.0)))
                dec_pts = float(e.get("decision_pts", e.get("points", 0.0)))
                ai["trades"] += 1
                if dec == "BUY":
                    ai["buys"] += 1
                else:
                    ai["sells"] += 1
                if net_r > 0:
                    ai["wins"] += 1
                if e.get("ambiguous"):
                    ai["ambiguous"] += 1

                ai["decision_pts"].append(dec_pts)
                ai["total_decision_pts"] += dec_pts
                day = dt.datetime.fromtimestamp(int(p.get("answer_unix", p.get("server_time", 0))), tz=dt.timezone.utc).strftime("%Y-%m-%d")
                ai["all_call_r"].append({
                    "req": p.get("req", ""),
                    "bar_key": int(p.get("bar_bucket", 0)),
                    "symbol": p.get("symbol", ""),
                    "direction": dec,
                    "net_r": net_r,
                    "day": day,
                })

                # Episode & USD-cluster deduplication (single source of truth for live + restart replay)
                w_eff = float(e.get("eff_weight", 1.0))
                if not e.get("episode_overlap", False):
                    ai["episode_r"].append(net_r)
                    ai["episode_w"].append(w_eff)
                    ms["n_eff"] += w_eff
                    ms["sum_r"] += net_r * w_eff
                    ms["trades"] += 1

                    ep_start = int(e.get("episode_start", 0))
                    ep_end = int(e.get("episode_end", 0))
                    if ep_end > 0:
                        scope = ("ai", name, p.get("symbol", ""), dec)
                        self._episode_until[scope] = max(self._episode_until.get(scope, 0), ep_end)
                        usd_sign = classify_usd_sign(p.get("symbol", ""), dec)
                        if usd_sign != 0:
                            win_sec = max(ep_end - ep_start, 3600)
                            ckey = (name, ep_start // win_sec, usd_sign)
                            self._cluster_windows[ckey] = self._cluster_windows.get(ckey, 0) + 1

                    # Credit strategies ONCE per independent (symbol, direction, bar_bucket) episode
                    for sname in p.get("strategies", []):
                        if sname in self._strategies and e["ts"] >= self._strategies[sname]["since"]:
                            dedup_tok = (sname, p.get("symbol", ""), int(p.get("bar_bucket", 0)))
                            if dedup_tok not in self._strategy_ep_credited:
                                self._strategy_ep_credited.add(dedup_tok)
                                self._strategies[sname]["samples"].append(net_r)
                                self._strategies[sname]["weights"].append(w_eff)
            elif dec == "HOLD":
                ai["holds"] += 1
                ai["decision_pts"].append(0.0)

        elif t == "hedge_update":
            # Replay deterministic sleeping-experts Hedge weight snapshot
            self._hedge_weights = dict(e.get("weights", self._hedge_weights))

        elif t in ("bias", "bias_v3"):
            self._biases[e["id"]] = dict(e)
            self._pending_bias[e["id"]] = self._biases[e["id"]]

        elif t in ("bias_grade", "bias_grade_v3"):
            b = self._biases.get(e["id"])
            if not b:
                return
            b["graded"] = e
            self._pending_bias.pop(e["id"], None)
            ai = self._ensure_ai(b["ai"])
            ai["bias_pts"].append(float(e.get("points", 0.0)))

        elif t in ("decision", "decision_v3"):
            self._decisions.append(dict(e))

        elif t == "shadow_stream":
            self._baselines[e["id"]] = dict(e)
            self._pending_baselines[e["id"]] = self._baselines[e["id"]]

        elif t == "shadow_grade":
            rec = self._baselines.get(e["id"])
            if not rec:
                return
            rec["graded"] = e
            self._pending_baselines.pop(e["id"], None)
            stream = rec.get("stream", "")
            if stream:
                self._baseline_returns.setdefault(stream, []).append({
                    "req": rec.get("req", ""),
                    "symbol": rec.get("symbol", ""),
                    "direction": rec.get("direction", "HOLD"),
                    "net_r": float(e.get("net_r", 0.0)),
                    "vetoed": bool(rec.get("vetoed", False)),
                    "day": rec.get("day", ""),
                    "variant": rec.get("variant", ""),
                })

        elif t == "watchlist":
            self._watchlist = list(e["symbols"])

        elif t == "research":
            self._last_research = e["date"]

    # ---------------------------------------------------------------- accessors
    def stats(self) -> dict[str, Any]:
        return {
            "ai": self._ai,
            "model_stats": self._model_stats,
            "hedge_weights": dict(self._hedge_weights),
            "strategies": self._strategies,
            "total_strategies_tried": self._total_strategies_tried,
            "pending": self._pending,
            "pending_bias": self._pending_bias,
            "pending_baselines": self._pending_baselines,
            "watchlist": self._watchlist,
            "last_research": self._last_research,
            "decisions": self._decisions,
            "baseline_returns": self._baseline_returns,
        }

    def climatology(self) -> dict[str, float]:
        tot = sum(self._barrier_counts.values())
        return {k: v / tot for k, v in self._barrier_counts.items()}

    def _compute_ece_and_murphy(self, pairs: list[tuple[float, float]], n_bins: int = 5) -> dict[str, float]:
        if len(pairs) < 5:
            return {"ece": 0.0, "rel": 0.0, "res": 0.0, "unc": 0.0}
        n = len(pairs)
        o_bar = sum(y for _, y in pairs) / n
        unc = o_bar * (1.0 - o_bar)
        bins: list[list[tuple[float, float]]] = [[] for _ in range(n_bins)]
        for p, y in pairs:
            idx = min(n_bins - 1, max(0, int(p * n_bins)))
            bins[idx].append((p, y))
        ece = rel = res = 0.0
        for b in bins:
            if not b:
                continue
            w = len(b) / n
            f_k = sum(p for p, _ in b) / len(b)
            o_k = sum(y for _, y in b) / len(b)
            ece += w * abs(o_k - f_k)
            rel += w * (f_k - o_k) ** 2
            res += w * (o_k - o_bar) ** 2
        return {"ece": round(ece, 4), "rel": round(rel, 4), "res": round(res, 4), "unc": round(unc, 4)}

    def _posterior_edge(self, returns: list[float], weights: list[float] | None = None) -> dict[str, float]:
        """Skeptical Gaussian posterior mu ~ N(0, prior_tau_r^2) on effective independent episodes."""
        tau2 = float(self.cfg["prior_tau_r"]) ** 2
        if not returns:
            return {"n_eff": 0.0, "mean_r": 0.0, "mu_post": 0.0, "se_post": math.sqrt(tau2), "p_pos": 0.5, "p_neg_bench": 0.0}
        ws = weights if (weights and len(weights) == len(returns)) else [1.0] * len(returns)
        n_eff = sum(ws)
        mean_r = sum(r * w for r, w in zip(returns, ws)) / max(n_eff, 1e-9)
        if len(returns) >= 3:
            var = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
            sigma2 = max(var, 0.25)
        else:
            sigma2 = 1.44  # conservative default sigma = 1.2R
        k = sigma2 / tau2
        mu_post = (n_eff * mean_r) / (n_eff + k)
        var_post = sigma2 / (n_eff + k)
        se_post = math.sqrt(max(var_post, 1e-9))
        p_pos = normal_cdf(mu_post / se_post)
        p_neg_bench = normal_cdf((float(self.cfg["bench_mu_thresh"]) - mu_post) / se_post)
        return {
            "n_eff": round(n_eff, 2),
            "mean_r": round(mean_r, 4),
            "mu_post": round(mu_post, 4),
            "se_post": round(se_post, 4),
            "p_pos": round(p_pos, 4),
            "p_neg_bench": round(p_neg_bench, 4),
        }

    def board(self) -> dict[str, dict[str, Any]]:
        c = self.cfg
        out: dict[str, dict[str, Any]] = {}
        for name in self.ais:
            a = self._ensure_ai(name)
            post = self._posterior_edge(a["episode_r"], a["episode_w"])
            total_calls = a["trades"] + a["holds"]
            coverage = a["trades"] / total_calls if total_calls else 0.0
            uptime = a["ok_calls"] / (a["ok_calls"] + a["errors"]) if (a["ok_calls"] + a["errors"]) else 1.0
            bss_mean = sum(a["brier_skills"]) / len(a["brier_skills"]) if a["brier_skills"] else 0.0
            cal = self._compute_ece_and_murphy(a["brier_pairs"])
            cus = cusum_alarm(a["episode_r"], k_ref=0.0, h_sigma=float(c["cusum_h_sigma"]))
            # Directional bias skew: BUY fraction minus realized UP fraction
            buy_share = a["buys"] / a["trades"] if a["trades"] else 0.5
            up_tot = a["realized_ups"] + a["realized_downs"]
            up_share = a["realized_ups"] / up_tot if up_tot else 0.5
            bias_skew = buy_share - up_share
            bench_alarm = post["n_eff"] >= c["bench_min_neff"] and post["p_neg_bench"] >= 0.95
            out[name] = {
                "model_id": self._current_model.get(name, "unseen"),
                "live_weight": 1.0,  # Equal weights live (eliminates finite-sample weight noise)
                "hedge_shadow_weight": round(self._hedge_weights.get(name, 1.0 / max(len(self.ais), 1)), 4),
                "total_decision_pts": round(a["total_decision_pts"], 3),
                "trades": a["trades"],
                "holds": a["holds"],
                "coverage": round(coverage, 3),
                "win_rate": round(a["wins"] / a["trades"], 3) if a["trades"] else 0.0,
                "n_eff": post["n_eff"],
                "mean_ep_r": post["mean_r"],
                "mu_post": post["mu_post"],
                "p_pos": post["p_pos"],
                "brier_skill": round(bss_mean, 4),
                "ece": cal["ece"],
                "bias_skew": round(bias_skew, 3),
                "bias_pts": round(sum(a["bias_pts"]), 3),
                "uptime": round(uptime, 3),
                "errors": a["errors"],
                "ambiguous_share": round(a["ambiguous"] / a["trades"], 3) if a["trades"] else 0.0,
                "cusum_alarm": cus["alarm"],
                "bench_alarm": bench_alarm,
            }
        return out

    def strategy_table(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        p_vals: dict[str, float] = {}
        for name, s in self._strategies.items():
            smp = s["samples"]
            ws = s.get("weights") or [1.0] * len(smp)
            post = self._posterior_edge(smp, ws)
            cus = cusum_alarm(smp, k_ref=0.0, h_sigma=float(self.cfg["cusum_h_sigma"]))
            adw = adwin_detect([(clamp(x, -1.0, 3.0) + 1.0) / 4.0 for x in smp], delta=float(self.cfg["adwin_delta"]))
            p_one_sided = max(1e-6, 1.0 - post["p_pos"])
            if post["n_eff"] >= 5:
                p_vals[name] = p_one_sided
            out[name] = {
                "status": s.get("status", "probation"),
                "desc": s["desc"],
                "n_ep": len(smp),
                "n_eff": post["n_eff"],
                "mean_r": post["mean_r"],
                "mu_post": post["mu_post"],
                "p_pos": post["p_pos"],
                "fdr_q": 1.0,
                "cusum_alarm": cus["alarm"],
                "adwin_drift": adw["drift"],
            }
        adj = bhy_fdr_adjusted(p_vals, total_trials=max(self._total_strategies_tried, len(out)))
        for name, q in adj.items():
            if name in out:
                out[name]["fdr_q"] = q
        return out

    # ---------------------------------------------------------------- recording calls & fills
    def record_calls(
        self,
        req: dict[str, Any],
        results: dict[str, dict[str, Any]],
        answer_unix: int | None = None,
        answer_server_time: int | None = None,
    ):
        """Lock every valid AI assessment into the hash-chained ledger BEFORE outcome exists.
        Errors/invalid schemas go to the separate reliability stream (never -0.20 pts).
        """
        bid, ask = float(req.get("bid", 0)), float(req.get("ask", 0))
        mid = (bid + ask) / 2.0
        spread = max(ask - bid, 0.0)
        atr = float(req.get("atr", 0))
        sl_atr = float(req.get("sl_atr", 1.5))
        tp_atr = float(req.get("tp_atr", 2.5))
        tf_sec = int(req.get("bar_seconds", self.cfg["decision_tf_seconds"]))
        req_srv = int(req.get("server_time", 0))
        ans_unix = int(answer_unix or time.time())
        req_unix = int(req.get("created_unix", ans_unix))
        elapsed = max(0, ans_unix - req_unix)
        ans_srv = int(answer_server_time or (req_srv + elapsed))
        bar_bucket = ans_srv - (ans_srv % max(tf_sec, 60))
        known = self.strategy_table()

        for ai_name, a in results.items():
            if not a.get("ok", False):
                self._append(
                    "error_event",
                    req=req["id"],
                    ai=ai_name,
                    symbol=req["symbol"],
                    model_id=a.get("model_id", "unknown"),
                    error=str(a.get("error", "invalid"))[:200],
                )
                continue

            dec = a["decision"]
            pid = f"{req['id']}:{ai_name}"
            entry = ask if dec == "BUY" else (bid if dec == "SELL" else mid)
            sl, tp = float(a.get("sl", 0.0)), float(a.get("tp", 0.0))
            if dec in ("BUY", "SELL"):
                sl, tp = normalize_levels(dec, entry, sl, tp, atr, sl_atr, tp_atr)
            strats = [s for s in a.get("strategies", []) if known.get(s, {}).get("status") in ("active", "probation")]

            self._append(
                "prediction_v3",
                id=pid,
                req=req["id"],
                ai=ai_name,
                model_id=a.get("model_id", "unknown"),
                symbol=req["symbol"],
                market_key=req.get("market_key", file_key(req["symbol"])),
                decision=dec,
                judge_verdict=a.get("judge_verdict", "NONE"),
                regime=a.get("regime", "UNCERTAIN"),
                p_up=float(a.get("p_up", 0.3333)),
                p_down=float(a.get("p_down", 0.3333)),
                p_neither=float(a.get("p_neither", 0.3334)),
                entry=entry,
                entry_mid=mid,
                sl=sl,
                tp=tp,
                spread=spread,
                atr=atr,
                sl_atr=sl_atr,
                tp_atr=tp_atr,
                server_time=req_srv,
                answer_server_time=ans_srv,
                answer_unix=ans_unix,
                bar_seconds=tf_sec,
                bar_bucket=bar_bucket,
                strategies=strats[:3],
                cites_news=bool(a.get("cites_news", False)),
                avg_logprob=a.get("avg_logprob"),
            )

    def record_fill(self, req_id: str, fill_data: dict[str, Any]):
        """Record actual EA execution fill so grading matches live P&L."""
        if req_id in self._fills:
            return
        payload = {k: v for k, v in fill_data.items() if k != "req"}
        self._append("fill", req=req_id, **payload)

    def record_shadow_stream(
        self,
        stream: str,
        req: dict[str, Any],
        direction: str,
        sl: float = 0.0,
        tp: float = 0.0,
        answer_server_time: int | None = None,
        vetoed: bool = False,
        variant: str = "",
    ):
        """Record a null baseline, quant-only, direct-vote, or A/B shadow trade graded identically."""
        bid, ask = float(req.get("bid", 0)), float(req.get("ask", 0))
        atr = float(req.get("atr", 0))
        entry = ask if direction == "BUY" else (bid if direction == "SELL" else (bid + ask) / 2.0)
        if direction in ("BUY", "SELL"):
            sl, tp = normalize_levels(direction, entry, sl, tp, atr, float(req.get("sl_atr", 1.5)), float(req.get("tp_atr", 2.5)))
        ans_srv = int(answer_server_time or req.get("server_time", 0))
        day = dt.datetime.fromtimestamp(int(req.get("created_unix", time.time())), tz=dt.timezone.utc).strftime("%Y-%m-%d")
        sid = f"sh:{stream}:{variant}:{req['id']}"
        self._append(
            "shadow_stream",
            id=sid,
            stream=stream,
            variant=variant,
            req=req["id"],
            symbol=req["symbol"],
            market_key=req.get("market_key", file_key(req["symbol"])),
            direction=direction,
            entry=entry,
            sl=sl,
            tp=tp,
            spread=max(ask - bid, 0.0),
            atr=atr,
            answer_server_time=ans_srv,
            bar_seconds=int(req.get("bar_seconds", self.cfg["decision_tf_seconds"])),
            vetoed=vetoed,
            day=day,
        )

    # ---------------------------------------------------------------- M1 answer-time grading
    def _load_grading_bars(self, market_dir: Path, key: str, bar_seconds: int, cache: dict[str, tuple[list[Bar], int]]) -> tuple[list[Bar], int]:
        if key in cache:
            return cache[key]
        m1 = read_bars(Path(market_dir) / f"{key}_M1.csv", drop_forming=True)
        if m1:
            cache[key] = (m1, 60)
            return cache[key]
        # Fallback to decision TF CSV if M1 is not exported yet
        tf_tag = "H1" if bar_seconds >= 3600 else "M15"
        bars = read_bars(Path(market_dir) / f"{key}_{tf_tag}.csv", drop_forming=True)
        step = 3600 if tf_tag == "H1" else 900
        cache[key] = (bars, step)
        return cache[key]

    def _effective_episode_meta(self, ai_name: str, symbol: str, direction: str, start_ts: int, end_ts: int) -> tuple[bool, float]:
        """Pure lookup returning (is_overlap, eff_cluster_weight) for episode & per-AI USD-cluster deduplication.
        State mutations happen exclusively inside _apply_entry so live and restart replay are 100% identical."""
        scope_key = ("ai", ai_name, symbol, direction)
        prev_end = self._episode_until.get(scope_key, 0)
        if start_ts < prev_end:
            return True, 0.0
        usd_sign = classify_usd_sign(symbol, direction)
        if usd_sign == 0:
            return False, 1.0
        win_sec = max(end_ts - start_ts, 3600)
        bucket = start_ts // win_sec
        ckey = (ai_name, bucket, usd_sign)
        m_prev = self._cluster_windows.get(ckey, 0)
        rho = float(self.cfg["cluster_rho"])
        # Marginal effective observation weight: first in cluster gets 1.0, each additional correlated pair gets (1 - rho)
        w_eff = 1.0 if m_prev == 0 else max(0.1, 1.0 - rho)
        return False, round(w_eff, 4)

    def grade_pending(self, market_dir: Path) -> int:
        c = self.cfg
        cache: dict[str, tuple[list[Bar], int]] = {}
        graded = 0
        req_resolved: dict[str, dict[str, float]] = {}  # req_id -> {ai: net_r} for sleeping-experts Hedge update

        for pid, p in list(self._pending.items()):
            key = p.get("market_key") or file_key(p["symbol"])
            bars, step_sec = self._load_grading_bars(market_dir, key, int(p.get("bar_seconds", c["decision_tf_seconds"])), cache)
            if not bars:
                continue

            # Strictly AFTER answer/fill timestamp — ZERO intra-bar lookahead (fixes G1!)
            fill = self._fills.get(p.get("req", ""))
            ans_srv = int(p.get("answer_server_time", p.get("server_time", 0)))
            horizon_sec = int(c["horizon_bars"]) * int(p.get("bar_seconds", c["decision_tf_seconds"]))
            first_bar_time = ((ans_srv // step_sec) + 1) * step_sec
            end_time = first_bar_time + horizon_sec
            window = [b for b in bars if b.time >= first_bar_time]
            if not window:
                continue

            # 1) Information stream: 3-way barrier Brier score (graded on ALL calls incl. HOLD)
            b_out = three_way_barrier_outcome(
                float(p.get("entry_mid", p["entry"])),
                float(p.get("atr", 0.0)),
                float(c["barrier_atr"]),
                window,
                end_time,
            )
            if b_out is None:
                continue  # wait until barrier resolves or horizon closes

            clim = self.climatology()
            y_vec = (1.0 if b_out == "UP_FIRST" else 0.0, 1.0 if b_out == "DOWN_FIRST" else 0.0, 1.0 if b_out == "NEITHER" else 0.0)
            p_vec = (float(p.get("p_up", 0.3333)), float(p.get("p_down", 0.3333)), float(p.get("p_neither", 0.3334)))
            c_vec = (clim["UP_FIRST"], clim["DOWN_FIRST"], clim["NEITHER"])
            brier = sum((pv - yv) ** 2 for pv, yv in zip(p_vec, y_vec))
            brier_clim = max(sum((cv - yv) ** 2 for cv, yv in zip(c_vec, y_vec)), 1e-6)
            brier_skill = 1.0 - (brier / brier_clim)

            dec = p["decision"]
            outcome = "HOLD"
            net_r = 0.0
            dec_pts = 0.0
            ambiguous = False
            overlap = False
            w_eff = 1.0

            if dec in ("BUY", "SELL"):
                entry = float(p["entry"])
                sl, tp = float(p["sl"]), float(p["tp"])
                comm_r = float(c["commission_r_default"])
                if fill and fill.get("direction") == dec and fill.get("fill_price", 0) > 0:
                    entry = float(fill["fill_price"])
                    risk = abs(entry - sl)
                    if risk > 0 and fill.get("commission_price") is not None:
                        comm_r = abs(float(fill["commission_price"])) / risk
                sim = simulate_trade(dec, entry, sl, tp, window, float(p.get("spread", 0.0)), end_time, comm_r)
                if sim is None:
                    continue
                outcome, net_r, ambiguous = sim
                net_r = clamp(net_r, -1.5, 6.0)
                dec_pts = net_r - float(c["decision_hurdle_tau"])
                overlap, w_eff = self._effective_episode_meta(p["ai"], p["symbol"], dec, first_bar_time, end_time)
                if not overlap:
                    req_resolved.setdefault(p["req"], {})[p["ai"]] = net_r

            clim_dup = p["req"] in self._clim_seen_reqs
            self._append(
                "grade_v3",
                id=pid,
                outcome=outcome,
                net_r=round(net_r, 4),
                decision_pts=round(dec_pts, 4),
                barrier_outcome=b_out,
                brier=round(brier, 4),
                brier_skill=round(brier_skill, 4),
                ambiguous=ambiguous,
                episode_overlap=overlap,
                eff_weight=w_eff,
                episode_start=first_bar_time,
                episode_end=end_time,
                clim_counted_dup=clim_dup,
            )
            graded += 1

        # Update shadow Sleeping-Experts Fixed-Share Hedge weights for resolved awake rounds
        for req_id, awake_rs in req_resolved.items():
            self._update_hedge_shadow(req_id, awake_rs)

        graded += self._grade_shadow_streams(market_dir, cache)
        graded += self._grade_biases(market_dir)
        if graded:
            self.update_strategy_status()
        return graded

    def _update_hedge_shadow(self, req_id: str, awake_rs: dict[str, float]):
        """Sleeping-experts Hedge with Fixed Share (Freund et al. 1997; Cesa-Bianchi & Lugosi §5.2)."""
        if not awake_rs or not self._hedge_weights:
            return
        eta = float(self.cfg["hedge_eta"])
        alpha = float(self.cfg["hedge_alpha"])
        w = dict(self._hedge_weights)
        awake = [a for a in awake_rs if a in w]
        if not awake:
            return
        awake_mass = sum(w[a] for a in awake)
        v = {}
        for a in awake:
            g = (clamp(awake_rs[a], -1.0, 3.0) + 1.0) / 4.0  # rescale [-1, 3]R -> [0, 1]
            v[a] = w[a] * math.exp(eta * g)
        v_sum = sum(v.values())
        if v_sum > 0:
            for a in awake:
                w[a] = v[a] * (awake_mass / v_sum)
        # Fixed-share mixing across all N experts (prevents weight death, enables fast regime recovery)
        n = len(w)
        tot = sum(w.values()) or 1.0
        new_w = {a: round(alpha / n + (1.0 - alpha) * (val / tot), 6) for a, val in w.items()}
        self._append("hedge_update", req=req_id, weights=new_w)

    def _grade_shadow_streams(self, market_dir: Path, cache: dict[str, tuple[list[Bar], int]]) -> int:
        c = self.cfg
        n = 0
        for sid, rec in list(self._pending_baselines.items()):
            key = rec.get("market_key") or file_key(rec["symbol"])
            bars, step_sec = self._load_grading_bars(market_dir, key, int(rec.get("bar_seconds", c["decision_tf_seconds"])), cache)
            if not bars:
                continue
            ans_srv = int(rec.get("answer_server_time", 0))
            horizon_sec = int(c["horizon_bars"]) * int(rec.get("bar_seconds", c["decision_tf_seconds"]))
            first_bar_time = ((ans_srv // step_sec) + 1) * step_sec
            end_time = first_bar_time + horizon_sec
            window = [b for b in bars if b.time >= first_bar_time]
            if not window:
                continue
            if rec["direction"] == "HOLD":
                if window[-1].time < end_time:
                    continue
                self._append("shadow_grade", id=sid, outcome="HOLD", net_r=0.0)
                n += 1
                continue
            sim = simulate_trade(
                rec["direction"],
                float(rec["entry"]),
                float(rec["sl"]),
                float(rec["tp"]),
                window,
                float(rec.get("spread", 0.0)),
                end_time,
                float(c["commission_r_default"]),
            )
            if sim is None:
                continue
            self._append("shadow_grade", id=sid, outcome=sim[0], net_r=round(clamp(sim[1], -1.5, 6.0), 4), ambiguous=sim[2])
            n += 1
        return n

    def _grade_biases(self, market_dir: Path) -> int:
        n = 0
        bp = float(self.cfg["bias_points"])
        for bid, b in list(self._pending_bias.items()):
            d1 = read_bars(Path(market_dir) / f"{b['market_key']}_D1.csv", drop_forming=False)
            later = [x for x in d1 if x.time > b["d1_bar_time"]]
            day = [x for x in d1 if x.time == b["d1_bar_time"]]
            if not later or not day:
                continue
            move = day[0].close - b["entry"]
            y = 1.0 if move > 0 else 0.0
            p_up = float(b.get("p_up", 0.5))
            # Strictly proper Brier skill transform: p=0.5 -> 0.0; p=1.0 right -> +bp; p=1.0 wrong -> -3*bp
            pts = bp * (1.0 - 4.0 * ((p_up - y) ** 2))
            self._append("bias_grade_v3", id=bid, move=round(move, 6), y=y, p_up=p_up, points=round(pts, 4))
            n += 1
        return n

    def track_symbols(self) -> list[str]:
        syms = {p["symbol"] for p in self._pending.values()} | {b["symbol"] for b in self._pending_bias.values()} | {
            s["symbol"] for s in self._pending_baselines.values()
        }
        return sorted(syms)

    # ---------------------------------------------------------------- Strategy Governance (Bayesian + CUSUM + FDR)
    def update_strategy_status(self):
        c = self.cfg
        table = self.strategy_table()
        active = [n for n, s in table.items() if s["status"] == "active"]
        for name, s in table.items():
            if s["status"] == "probation" and s["n_eff"] >= c["probation_min_neff"]:
                if s["p_pos"] >= c["probation_prob_thresh"] and s["fdr_q"] <= c["fdr_alpha"]:
                    self._append(
                        "strategy", name=name, action="promote", status="active",
                        reason=f"n_eff={s['n_eff']:.1f} mu_post={s['mu_post']:+.3f}R P>0={s['p_pos']:.3f} q={s['fdr_q']:.3f}",
                    )
                elif (1.0 - s["p_pos"]) >= c["probation_prob_thresh"]:
                    self._append(
                        "strategy", name=name, action="retire", status="retired",
                        reason=f"probation failed: n_eff={s['n_eff']:.1f} mu_post={s['mu_post']:+.3f}R",
                    )
            elif s["status"] == "active" and s["cusum_alarm"] and len(active) > 1:
                self._append(
                    "strategy", name=name, action="retire", status="retired",
                    reason=f"CUSUM drift alarm (n_eff={s['n_eff']:.1f}, mean={s['mean_r']:+.3f}R)",
                )
                active.remove(name)

    # ---------------------------------------------------------------- Decisions (Hybrid Judge & Direct Vote)
    def decide(
        self,
        req: dict[str, Any],
        results: dict[str, dict[str, Any]],
        quant_candidate: dict[str, Any] | None = None,
        calendar_csv: str = "",
        record: bool = True,
    ) -> dict[str, Any]:
        """Compute live decision (hybrid_judge or direct_vote) + shadow comparisons."""
        from news_pipeline import news_corroborated_by_calendar

        c = self.cfg
        valid = {a: r for a, r in results.items() if r.get("ok")}
        digits = int(req.get("digits", 5))
        atr = float(req.get("atr", 0.0))
        sl_atr = float(req.get("sl_atr", 1.5))
        tp_atr = float(req.get("tp_atr", 2.5))

        # --- Always compute Direct 2-of-3 Equal-Weighted Vote (used live in direct_vote, shadow in hybrid_judge)
        direct = self._direct_vote(req, valid, calendar_csv)

        # --- Compute Hybrid Quant Candidate + Multi-LLM Judge/Veto
        hybrid = {"decision": "NONE", "sl": 0.0, "tp": 0.0, "mult": 1.0, "reason": "no quant candidate", "vetoed": False}
        if quant_candidate and quant_candidate.get("signal") in ("BUY", "SELL"):
            qside = quant_candidate["signal"]
            qsl, qtp = float(quant_candidate["sl"]), float(quant_candidate["tp"])
            entry = float(req["ask"] if qside == "BUY" else req["bid"])
            qsl, qtp = normalize_levels(qside, entry, qsl, qtp, atr, sl_atr, tp_atr)

            if len(valid) < c["min_votes"]:
                hybrid = {"decision": "NONE", "sl": 0.0, "tp": 0.0, "mult": 1.0, "reason": "fewer than 2 valid AI judges", "vetoed": True}
            else:
                vetos = [a for a, r in valid.items() if r.get("judge_verdict") == "VETO"]
                halves = [a for a, r in valid.items() if r.get("judge_verdict") == "HALF_SIZE"]
                approves = [a for a, r in valid.items() if r.get("judge_verdict") == "APPROVE"]
                # Also veto if >=2 AIs explicitly predict the OPPOSITE direction
                opp = "SELL" if qside == "BUY" else "BUY"
                opp_votes = [a for a, r in valid.items() if r.get("decision") == opp]
                veto_thresh = 2 if len(valid) >= 3 else 1

                if len(vetos) >= veto_thresh or len(opp_votes) >= 2:
                    hybrid = {
                        "decision": "NONE",
                        "sl": 0.0,
                        "tp": 0.0,
                        "mult": 1.0,
                        "reason": f"VETOED {quant_candidate['strategy']} {qside} (veto={vetos}, opp={opp_votes})",
                        "vetoed": True,
                    }
                else:
                    base_mult = float(quant_candidate.get("risk_scale", 1.0))
                    if len(halves) >= len(approves) and halves:
                        base_mult *= 0.5
                    # Action-conditioned gating: if any judge cites uncorroborated web news, halve size
                    uncorrob = any(
                        r.get("cites_news") and not news_corroborated_by_calendar(req["symbol"], calendar_csv, r.get("news_sources", []))
                        for r in valid.values()
                    )
                    if uncorrob:
                        base_mult *= 0.5
                    mult = clamp(base_mult, 0.25, float(c["max_risk_mult"]))
                    hybrid = {
                        "decision": qside,
                        "sl": round(qsl, digits),
                        "tp": round(qtp, digits),
                        "mult": round(mult, 2),
                        "reason": f"HYBRID {quant_candidate['strategy']} {qside} approved (app={len(approves)} half={len(halves)} veto={len(vetos)})",
                        "vetoed": False,
                    }

        chosen = hybrid if c["mode"] == "hybrid_judge" else direct
        chosen["shadow_direct"] = direct
        chosen["shadow_hybrid"] = hybrid
        chosen["mode"] = c["mode"]

        # Detect synchronized 3-of-3 directional consensus with web-news citation (poisoning alert signal)
        buys = [a for a, r in valid.items() if r.get("decision") == "BUY"]
        sells = [a for a, r in valid.items() if r.get("decision") == "SELL"]
        sync_news_flip = (len(valid) >= 3) and (len(buys) == len(valid) or len(sells) == len(valid)) and any(
            r.get("cites_news") for r in valid.values()
        )
        chosen["sync_news_alert"] = sync_news_flip

        if record:
            self._append(
                "decision_v3",
                req=req.get("id", ""),
                symbol=req.get("symbol", ""),
                decision=chosen["decision"],
                mode=c["mode"],
                mult=chosen["mult"],
                vetoed=bool(hybrid.get("vetoed", False)),
                quant_signal=(quant_candidate or {}).get("signal", "NONE"),
                direct_signal=direct["decision"],
                sync_news_alert=sync_news_flip,
            )
        return chosen

    def _direct_vote(self, req: dict[str, Any], valid: dict[str, dict[str, Any]], calendar_csv: str) -> dict[str, Any]:
        from news_pipeline import news_corroborated_by_calendar

        c = self.cfg
        if len(valid) < c["min_votes"]:
            return {"decision": "NONE", "sl": 0.0, "tp": 0.0, "mult": 1.0, "reason": "fewer than 2 valid AIs"}
        need = int(c["min_votes"])
        buys = [a for a, r in valid.items() if r["decision"] == "BUY"]
        sells = [a for a, r in valid.items() if r["decision"] == "SELL"]
        side = "BUY" if len(buys) >= need else ("SELL" if len(sells) >= need else None)
        if not side:
            return {"decision": "NONE", "sl": 0.0, "tp": 0.0, "mult": 1.0, "reason": f"no 2-of-3 majority (BUY {len(buys)}, SELL {len(sells)})"}

        agree = buys if side == "BUY" else sells
        entry = float(req["ask"] if side == "BUY" else req["bid"])
        atr = float(req.get("atr", 0.0))
        sl_atr, tp_atr = float(req.get("sl_atr", 1.5)), float(req.get("tp_atr", 2.5))
        sls, tps = [], []
        for a in agree:
            s_, t_ = normalize_levels(side, entry, valid[a].get("sl", 0.0), valid[a].get("tp", 0.0), atr, sl_atr, tp_atr)
            sls.append(s_)
            tps.append(t_)
        # Equal-weighted mean SL/TP
        sl = sum(sls) / len(sls)
        tp = sum(tps) / len(tps)

        # Downward-only multiplier: shrink if uncorroborated news drove the trade
        mult = 1.0
        uncorrob = any(
            valid[a].get("cites_news") and not news_corroborated_by_calendar(req["symbol"], calendar_csv, valid[a].get("news_sources", []))
            for a in agree
        )
        if uncorrob:
            mult = 0.5
        mult = clamp(mult, 0.5, float(c["max_risk_mult"]))
        digits = int(req.get("digits", 5))
        return {
            "decision": side,
            "sl": round(sl, digits),
            "tp": round(tp, digits),
            "mult": round(mult, 2),
            "reason": f"DIRECT {side} {len(agree)}/{len(valid)} equal-weight{' (uncorrob news 0.5x)' if uncorrob else ''}",
        }

    # ---------------------------------------------------------------- Scientific Validation Suite
    def pairwise_error_correlation(self) -> dict[str, dict[str, Any]]:
        """Measure P(B wrong & same side | A wrong) across model pairs (Kim et al., ICML 2025)."""
        by_req: dict[str, dict[str, tuple[str, float]]] = {}
        for ai_name, a in self._ai.items():
            for row in a["all_call_r"]:
                by_req.setdefault(row["req"], {})[ai_name] = (row["direction"], row["net_r"])
        out: dict[str, dict[str, Any]] = {}
        names = sorted(self._ai.keys())
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                both_wrong = same_wrong = shared = 0
                for votes in by_req.values():
                    if a in votes and b in votes:
                        shared += 1
                        da, ra = votes[a]
                        db, rb = votes[b]
                        if ra < 0 and rb < 0:
                            both_wrong += 1
                            if da == db:
                                same_wrong += 1
                out[f"{a}_vs_{b}"] = {
                    "shared_trades": shared,
                    "both_wrong": both_wrong,
                    "same_wrong_rate": round(same_wrong / both_wrong, 3) if both_wrong else None,
                }
        return out

    def within_bar_permutation_test(self, ai_name: str, n_perms: int = 500, seed: int = 42) -> dict[str, Any]:
        """Shuffle directions across symbols within the same bar_bucket to test skill vs chance (#1630)."""
        rows = self._ai.get(ai_name, {}).get("all_call_r", [])
        by_bar: dict[int, list[dict[str, Any]]] = {}
        for r in rows:
            by_bar.setdefault(r["bar_key"], []).append(r)
        multi_bars = [grp for grp in by_bar.values() if len(grp) >= 2]
        if len(multi_bars) < 5:
            return {"n_bars": len(multi_bars), "obs_mean_r": 0.0, "p_value": None}

        obs_vals = [r["net_r"] for grp in multi_bars for r in grp]
        obs_mean = sum(obs_vals) / len(obs_vals)
        rng = random.Random(seed)
        exceed = 0
        for _ in range(n_perms):
            perm_sum = 0.0
            for grp in multi_bars:
                dirs = [r["direction"] for r in grp]
                rng.shuffle(dirs)
                for r, d_shuf in zip(grp, dirs):
                    perm_sum += r["net_r"] if d_shuf == r["direction"] else -r["net_r"]
            if (perm_sum / len(obs_vals)) >= obs_mean:
                exceed += 1
        return {
            "n_bars": len(multi_bars),
            "n_calls": len(obs_vals),
            "obs_mean_r": round(obs_mean, 4),
            "p_value": round((exceed + 1) / (n_perms + 1), 4),
        }

    def day_block_bootstrap_ci(self, returns_by_day: dict[str, list[float]], n_boot: int = 500, seed: int = 42) -> dict[str, Any]:
        """Resample whole UTC days to obtain a 95% CI robust to intraday overlap & cross-pair correlation."""
        days = sorted(d for d, vals in returns_by_day.items() if vals)
        if len(days) < 5:
            flat = [v for vals in returns_by_day.values() for v in vals]
            mean = sum(flat) / len(flat) if flat else 0.0
            return {"days": len(days), "mean": round(mean, 4), "ci_low": None, "ci_high": None}
        rng = random.Random(seed)
        means: list[float] = []
        for _ in range(n_boot):
            sample: list[float] = []
            for _ in range(len(days)):
                sample.extend(returns_by_day[rng.choice(days)])
            if sample:
                means.append(sum(sample) / len(sample))
        means.sort()
        lo = means[int(0.025 * len(means))]
        hi = means[min(len(means) - 1, int(0.975 * len(means)))]
        flat = [v for d in days for v in returns_by_day[d]]
        return {"days": len(days), "mean": round(sum(flat) / len(flat), 4), "ci_low": round(lo, 4), "ci_high": round(hi, 4)}

    # ---------------------------------------------------------------- Daily Research (Suffix-Safe!)
    def resolve_broker_symbol(self, sym: str, available: list[str], watchlist: list[str] | None = None) -> str | None:
        """Resolve normalized symbol ('XAUUSD') to exact broker symbol ('XAUUSD.m'). Fixes bug G3!"""
        pool = list(watchlist or []) + list(available or [])
        avail_map = {norm_symbol(s): s for s in pool if s}
        n = norm_symbol(sym)
        if not n:
            return None
        if n in avail_map:
            return avail_map[n]
        for k, v in avail_map.items():
            if len(n) >= 6 and k.startswith(n):
                return v
        return None

    def record_biases(
        self,
        date: str,
        ai: str,
        biases: dict[str, dict[str, Any]],
        market_dir: Path,
        available: list[str] | None = None,
        watchlist: list[str] | None = None,
    ):
        """Record proper probabilistic daily biases (p_up in [0, 1]) resolving broker suffixes."""
        for raw_sym, info in biases.items():
            resolved = self.resolve_broker_symbol(raw_sym, available or [], watchlist or self._watchlist) or raw_sym
            key = file_key(resolved)
            m1 = read_bars(Path(market_dir) / f"{key}_M1.csv", drop_forming=False)
            m15 = m1 or read_bars(Path(market_dir) / f"{key}_M15.csv", drop_forming=False) or read_bars(Path(market_dir) / f"{key}_H1.csv", drop_forming=False)
            d1 = read_bars(Path(market_dir) / f"{key}_D1.csv", drop_forming=False)
            if not m15 or len(d1) < 2:
                continue
            p_up = clamp(float(info.get("p_up", 0.5)), 0.0, 1.0)
            self._append(
                "bias_v3",
                id=f"{date}:{ai}:{resolved}",
                ai=ai,
                symbol=resolved,
                market_key=key,
                p_up=round(p_up, 4),
                entry=m15[-1].close,
                d1_bar_time=d1[-1].time,
            )

    def apply_research(
        self,
        date: str,
        results: dict[str, dict[str, Any]],
        available: list[str],
        current: list[str],
        max_symbols: int,
        votes_needed: int,
    ) -> dict[str, Any]:
        voters = {a: r for a, r in results.items() if r.get("ok")}

        def tally(field: str) -> dict[str, set[str]]:
            votes: dict[str, set[str]] = {}
            for a, r in voters.items():
                for s in r.get(field, []):
                    real = self.resolve_broker_symbol(s, available, current)
                    if real:
                        votes.setdefault(real, set()).add(a)
            return votes

        changes: dict[str, Any] = {"added": [], "removed": [], "strategies": [], "lab_proposals": []}
        wl = list(current)
        for sym, who in sorted(tally("watchlist_remove").items(), key=lambda kv: -len(kv[1])):
            if sym in wl and len(who) >= votes_needed and len(wl) > 1:
                wl.remove(sym)
                changes["removed"].append(f"{sym} ({', '.join(sorted(who))})")
        for sym, who in sorted(tally("watchlist_add").items(), key=lambda kv: -len(kv[1])):
            if sym not in wl and len(who) >= votes_needed and len(wl) < max_symbols:
                wl.append(sym)
                changes["added"].append(f"{sym} ({', '.join(sorted(who))})")
        if wl != current:
            self._append("watchlist", symbols=wl, date=date, added=changes["added"], removed=changes["removed"])

        table = self.strategy_table()
        retire_votes: dict[str, set[str]] = {}
        for a, r in voters.items():
            for s in r.get("strategy_retire", []):
                retire_votes.setdefault(strat_name(s), set()).add(a)
        active_n = sum(1 for s in table.values() if s["status"] == "active")
        for name, who in retire_votes.items():
            if table.get(name, {}).get("status") in ("active", "probation") and len(who) >= votes_needed and (
                table[name]["status"] == "probation" or active_n > 1
            ):
                self._append("strategy", name=name, action="retire", status="retired", reason=f"research vote ({', '.join(sorted(who))})")
                if table[name]["status"] == "active":
                    active_n -= 1
                changes["strategies"].append(f"retired {name}")

        # Collect structured offline Quant Lab proposals (NEVER auto-deployed without walk-forward DSR/PBO validation!)
        for a, r in voters.items():
            lp = r.get("lab_proposal")
            if isinstance(lp, dict) and lp.get("template") in ("trend_pullback", "osler_breakout"):
                changes["lab_proposals"].append({"by": a, **lp})

        self._append("research", date=date, ais=sorted(results), changes=changes)
        return changes

    # ---------------------------------------------------------------- Clean, De-Anchored Reports
    def scoreboard_text(self) -> str:
        lines = []
        for name, b in sorted(self.board().items(), key=lambda kv: kv[1]["mu_post"], reverse=True):
            flags = []
            if b["cusum_alarm"]:
                flags.append("CUSUM_DRIFT")
            if b["bench_alarm"]:
                flags.append("BENCH_ALARM")
            flag_str = f" [{' '.join(flags)}]" if flags else ""
            lines.append(
                f"  {name:8s} [{b['model_id'][:18]:18s}] | n_eff={b['n_eff']:5.1f} meanR={b['mean_ep_r']:+.3f} "
                f"post={b['mu_post']:+.3f}(P>0:{b['p_pos']*100:4.0f}%) | BSS={b['brier_skill']:+.3f} ECE={b['ece']:.3f} | "
                f"cov={b['coverage']*100:3.0f}% skew={b['bias_skew']:+.2f} | up={b['uptime']*100:3.0f}% | "
                f"w_live={b['live_weight']:.2f} w_hedge={b['hedge_shadow_weight']:.2f}{flag_str}"
            )
        return "\n".join(lines)

    def strategies_text(self) -> str:
        out = []
        for status in ("active", "probation", "retired"):
            for name, s in sorted(self.strategy_table().items(), key=lambda kv: kv[1]["mu_post"], reverse=True):
                if s["status"] == status:
                    out.append(
                        f"  [{status.upper():9s}] {name:22s} n_eff={s['n_eff']:5.1f} mean={s['mean_r']:+.3f}R "
                        f"post={s['mu_post']:+.3f}R P>0={s['p_pos']:.2f} q={s['fdr_q']:.2f}"
                        f"{' [CUSUM]' if s['cusum_alarm'] else ''}{' [ADWIN]' if s['adwin_drift'] else ''}"
                    )
        return "\n".join(out)

    def ab_report_text(self) -> str:
        """Compare Quant-Only vs Hybrid Quant+Judge (Veto Alpha) vs Direct Vote vs Null Baselines."""
        lines = ["=== SCIENTIFIC BENCHMARK & A/B REPORT ==="]
        for stream, rows in self._baseline_returns.items():
            traded = [r for r in rows if r["direction"] in ("BUY", "SELL")]
            by_day: dict[str, list[float]] = {}
            for r in traded:
                by_day.setdefault(r["day"] or "unknown", []).append(r["net_r"])
            ci = self.day_block_bootstrap_ci(by_day)
            ci_str = f"[{ci['ci_low']:+.3f}, {ci['ci_high']:+.3f}]" if ci["ci_low"] is not None else "[need >=5 days]"
            lines.append(f"  {stream:14s}: n={len(traded):4d}  mean_netR={ci['mean']:+.4f}  95% day-boot CI {ci_str}")

        # Veto Alpha: compare approved vs vetoed quant candidates
        q_rows = [r for r in self._baseline_returns["quant_only"] if r["direction"] in ("BUY", "SELL")]
        if q_rows:
            app = [r["net_r"] for r in q_rows if not r["vetoed"]]
            vet = [r["net_r"] for r in q_rows if r["vetoed"]]
            m_app = sum(app) / len(app) if app else 0.0
            m_vet = sum(vet) / len(vet) if vet else 0.0
            lines.append(
                f"  VETO ALPHA    : approved n={len(app)} ({m_app:+.4f}R) vs vetoed n={len(vet)} ({m_vet:+.4f}R) "
                f"-> lift={m_app - m_vet:+.4f}R"
            )

        # Pairwise error correlation
        corr = self.pairwise_error_correlation()
        if corr:
            lines.append("  ERROR CORR    : " + " | ".join(
                f"{k}={v['same_wrong_rate'] if v['same_wrong_rate'] is not None else 'n/a'} (bw={v['both_wrong']})"
                for k, v in corr.items()
            ))

        # Within-bar permutation test per AI
        for ai_name in self.ais:
            pt = self.within_bar_permutation_test(ai_name)
            p_str = f"p={pt['p_value']:.4f}" if pt["p_value"] is not None else "need >=5 multi-symbol bars"
            lines.append(f"  PERM {ai_name:8s}: bars={pt['n_bars']} meanR={pt['obs_mean_r']:+.4f} ({p_str})")
        return "\n".join(lines)
