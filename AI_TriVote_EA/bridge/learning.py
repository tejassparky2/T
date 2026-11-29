"""
Learning engine for the AI TriVote bridge.

Everything here is computed by the bridge from REAL PRICE DATA exported by the EA.
The AIs only ever send text; nothing they write can change a score:

  * every AI call is stored as a "prediction" in a hash-chained ledger (state/ledger.jsonl)
    at the moment it is made - entry price comes from the EA's bid/ask, not from the AI;
  * predictions are graded later against real bars that came AFTER the call: M1 bars from the moment
    the answers arrived when the EA exports them (the same moment the EA can trade), otherwise bars of
    the decision timeframe from the request bar; spread included, a bar touching SL and TP counts as SL;
  * all scores, weights and strategy statuses are re-derived by replaying the ledger, so there is
    no "score" field anyone could edit; a modified ledger fails the hash check and the bridge stops.

Scoring (from reports/Improving AI TriVote trading system.md and research_notes/):
  * BUY/SELL decision score = R after spread AND commission, minus a hurdle tau. HOLD = 0.
    ERROR (CLI timeout / quota) is an abstention, tracked as reliability, not points.
    HOLD cannot be used to hide: the AIs never see any score, and every call (HOLD included) carries a
    probability forecast graded with a proper Brier score; HOLD rates are monitored and alerted.
  * Overlapping calls are merged into EPISODES (same AI, same direction, same cluster - all USD legs incl.
    XAU/XAG are one USD bet - while an earlier call of the episode is still inside its horizon).
  * Votes use EQUAL weights; a shrinkage weight is computed in shadow only.
  * Null baselines graded the same way: random entries, a D1 trend rule, never trading. Every request
    also stores the outcome of BOTH directions ("_ref"), which powers a within-cycle permutation test,
    the climatology baseline for the probability scores, and direction-bias checks.
  * Shadow streams: every directional call is also graded with H1 stops/horizon ("<ai>@H1"); real fills
    reported by the EA are graded as "_live" (slippage included).
  * Champion / challenger: the live decision settings ("champion", i.e. main) can only be changed through a
    bounded menu. Challengers (proposed by the AIs in daily research, or by hand) are evaluated FORWARD-ONLY on
    the same requests as the champion - free, because every request logs every vote and the outcome of both
    directions - and replace the champion only when they win day by day with a multiplicity-corrected margin.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------------------------
SEED_STRATEGIES = {
    "trend_pullback": "Trade in the D1/H4 trend direction after a pullback to H1 support/resistance or the "
                      "20/50 EMA; enter on a lower-timeframe rejection candle.",
    "breakout_retest": "Decisive break of a round number or clear H1/H4 range/level; enter on the retest of the "
                       "broken level (stops cluster beyond round numbers, so breaks tend to follow through).",
    "range_reversion": "In a sideways H4 market, fade the range edges at strong support/resistance after a "
                       "reversal candle.",
    "session_breakout": "London / New York open breakout of the Asian-session range in the direction of the "
                        "higher-timeframe bias.",
    "liquidity_sweep": "Price sweeps a prior high/low (stop hunt) and closes back inside; trade the reversal "
                       "(ICT/SMC style).",
    "momentum_divergence": "Momentum divergence (e.g. RSI vs price on H1) at an extreme / key level; trade the "
                           "reversal.",
    "fundamental_bias": "Trade the dominant macro driver (rates, central-bank tone, risk sentiment, data "
                        "surprises) when the chart confirms it.",
    "news_momentum": "After a high-impact release, trade continuation once the first candle closes beyond "
                     "the pre-news range.",
}
# no supporting evidence (research notes Q1-Q3): tracked and citable, but only half size until they prove themselves
UNPROVEN_SEEDS = ("liquidity_sweep", "session_breakout", "news_momentum", "range_reversion", "momentum_divergence")
LIVE_STATUSES = ("active", "probation", "unproven")

BASELINES = ("_random", "_trend")          # graded like an AI, never vote; "_flat" is 0 by definition
ENSEMBLE = "_ensemble"                     # the bridge's final decision, graded the same way
SYSTEM_STREAMS = (ENSEMBLE, "_live", "_drought")
HARD_MAX_RISK_MULT = 1.0                   # the multiplier may only REDUCE size - not configurable

DEFAULT_LEARNING = {
    "horizon_bars": 16,          # decision-timeframe bars a virtual trade may run (EA closes live trades too)
    "min_votes": 2,              # active AIs that must agree
    # ---- decision score: net R - tau, HOLD = 0
    "tau_r": 0.04,               # hurdle per trade in R
    "commission_atr": 0.05,      # round-trip commission + slippage in ATR units when no price is set
    "commission_price": {},      # per symbol round-trip cost in PRICE units, e.g. {"EURUSD": 0.00008}
    # ---- probability forecast (proper multi-class Brier score, separate stream)
    "prob_k_atr": 1.5,           # P_UP = bid touches +k*ATR before -k*ATR within the horizon
    "bias_scale": 0.30,          # daily bias: 0.3 * (1 - 4 (p_up - y)^2)
    # ---- statistics
    "sd_floor": 0.5,
    "prior_sd": 0.10,            # skeptical prior on any edge: N(0, 0.1^2) R per episode
    # ---- weighting: equal live, shrinkage in shadow
    "weighting": "equal",
    "shadow_k": 150,
    "weight_min": 0.5,
    "weight_max": 1.5,
    # ---- benching
    "bench_min_episodes": 100,
    "bench_edge": -0.05,
    "bench_prob": 0.95,
    # ---- strategies
    "max_strategies": 14,
    "max_probation": 3,
    "promote_min_episodes": 30,
    "promote_prob": 0.90,
    "fdr_q": 0.10,
    "retire_prob": 0.90,
    "cusum_h": 30.0,
    "cusum_k": 0.0,
    "unproven_mult": 0.5,        # size when the agreeing AIs cite only unproven strategies
    # ---- sizing / gates
    "max_risk_mult": 1.0,        # capped at HARD_MAX_RISK_MULT in code
    "min_risk_mult": 0.5,
    "spread_median_mult": 2.0,   # no trade when spread > this x the symbol's median spread for that hour
    "spread_median_min": 20,     # ... once that many samples exist
    "web_flip_mult": 0.5,        # size when ALL agreeing AIs cite web pages and the symbol was flat last decision
    # ---- shadow streams
    "shadow_h1": True,           # also grade every directional call with H1 stops and an H1 horizon
    "shadow_sl_atr": 1.5,
    "shadow_tp_atr": 3.0,
    # ---- drought mode (no evidence it helps; off by default, a small separately-tracked slice if on)
    "drought_decisions": 0,
    "drought_lead_conf": 65,
    "drought_risk_mult": 0.25,
    "lean_prob_gap": 0.15,
    # ---- monitoring (bridge log / EA chart only - never shown to the AIs)
    "hold_alert_rate": 0.95,
    "hold_alert_calls": 50,
    "error_alert_rate": 0.30,
    "no_trade_alert": 200,
    # ---- baselines
    "baselines": True,
    # ---- champion / challenger
    "auto_promote": True,        # False = a winning challenger waits for --promote
    "max_challengers": 3,        # running at once (every one ever tried raises the bar for the next)
    "challenger_min_days": 20,   # trading days of forward data before any verdict
    "challenger_max_days": 60,   # retired as "no clear difference" after this
    "challenger_min_diff": 20,   # requests where challenger and champion disagree, at least
    "challenger_alpha": 0.05,    # one-sided, divided by the number of challengers ever tried
    "challenger_retire_t": -2.0, # retired early when clearly worse
    # ---- adaptive layer (adaptive.py): strategy library + contextual bandit + meta-model, shadow first
    "seed_adaptive_challengers": True,   # bridge adds "decision_source=bandit/meta" challengers once
    "meta_min_samples": 150,     # graded candidate samples before the meta-model acts
    "meta_l2": 20.0,
    "meta_margin": 0.05,         # predicted net R a candidate must clear
    "explore_mult": 0.5,         # live size when the bandit's pick is still uncertain (P(edge>0) < 0.8)
}

STRAT_NAME_RE = re.compile(r"[^a-z0-9_]+")
URL_RE = re.compile(r"https?://[^\s)<>\]\[\"'`,|]+", re.I)


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def strat_name(s: str) -> str:
    s = STRAT_NAME_RE.sub("_", (s or "").strip().lower().replace(" ", "_").replace("-", "_")).strip("_")
    return s[:30]


def norm_symbol(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def file_key(sym: str) -> str:
    """Same rule as FileKey() in the EA."""
    return re.sub(r"[^A-Za-z0-9]", "_", sym)


def cluster_key(symbol: str, direction: str) -> tuple:
    """Correlated exposures share a key: every USD leg (incl. XAUUSD/XAGUSD) is one USD long/short bet."""
    s = norm_symbol(symbol)
    base, quote = s[:3], s[3:6]
    buy = direction == "BUY"
    if quote == "USD":
        return ("USD", "short" if buy else "long")
    if base == "USD":
        return ("USD", "long" if buy else "short")
    return (s[:6] or s, direction)


def phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def summarize(vals: list[float], prior_sd: float = 0.10, sd_floor: float = 0.5) -> dict:
    """Mean / sd / t of episode values plus a normal posterior under a skeptical N(0, prior_sd^2) prior."""
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": 0.0, "sd": 0.0, "t": 0.0, "post_mean": 0.0, "post_sd": prior_sd, "p_pos": 0.5}
    m = sum(vals) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (n - 1)) if n > 1 else 0.0
    s = max(sd, sd_floor)
    prec = n / s ** 2 + 1 / prior_sd ** 2
    v = 1 / prec
    pm = v * n * m / s ** 2
    return {"n": n, "mean": m, "sd": sd, "t": m / (s / math.sqrt(n)), "post_mean": pm,
            "post_sd": math.sqrt(v), "p_pos": phi(pm / math.sqrt(v))}


def prob_below(summary: dict, x: float) -> float:
    return phi((x - summary["post_mean"]) / summary["post_sd"])


def build_episodes(items: list[tuple]) -> list[dict]:
    """items: (key, start, end, value). Items with the same key whose start falls before the current end of
    that key's open episode are merged into it (end extends). Returns episodes in start order."""
    open_: dict = {}
    eps = []
    for key, start, end, val in sorted(items, key=lambda x: x[1]):
        ep = open_.get(key)
        if ep is not None and start < ep["end"]:
            ep["vals"].append(val)
            ep["end"] = max(ep["end"], end)
        else:
            ep = {"key": key, "start": start, "end": end, "vals": [val]}
            open_[key] = ep
            eps.append(ep)
    for ep in eps:
        ep["value"] = sum(ep["vals"]) / len(ep["vals"])
    return eps


def mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def inv_phi(q: float) -> float:
    lo, hi = -10.0, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if phi(mid) < q else (lo, mid)
    return (lo + hi) / 2


# --------------------------------------------------------------------------------------------
# Champion / challenger: the ONLY settings a challenger may change, with hard bounds
# --------------------------------------------------------------------------------------------
POLICY_MENU = {
    "min_votes": ("int", 2, 3, "AIs that must agree (3 = unanimous)"),
    "allow_lone": ("bool", None, None, "also trade 1 BUY/SELL vote when nobody votes the other way"),
    "trend_filter": ("choice", ("off", "with_d1"), None, "with_d1 = only trade in the D1 trend direction"),
    "max_spread_atr": ("float", 0.0, 0.5, "skip when spread / ATR is above this (0 = off)"),
    "min_prob_edge": ("float", 0.0, 0.5, "agreeing AIs' average P(side) - P(other side) must reach this (0 = off)"),
    "block_server_hours": ("hours", None, None, "broker-server hours (0-23) with no new trades"),
    "skip_unproven_only": ("bool", None, None, "skip trades that cite only unproven strategies"),
    "sl_atr": ("float", 1.0, 3.0, "fixed stop in ATR instead of the AIs' levels (0 = AI levels)"),
    "tp_atr": ("float", 1.0, 6.0, "fixed target in ATR (0 = AI levels / EA default)"),
    "decision_source": ("choice", ("vote", "bandit", "meta"),
                        None, "who picks the trade: the 3-AI vote, the RL bandit over all strategies, or the ML meta-model"),
}


def default_policy(min_votes: int = 2) -> dict:
    return {"min_votes": min_votes, "allow_lone": False, "trend_filter": "off", "max_spread_atr": 0.0,
            "min_prob_edge": 0.0, "block_server_hours": [], "skip_unproven_only": False, "sl_atr": 0.0, "tp_atr": 0.0,
            "decision_source": "vote"}


def _coerce(key: str, v):
    kind, lo, hi, _ = POLICY_MENU[key]
    if kind == "bool":
        if isinstance(v, bool):
            return v
        t = str(v).strip().lower()
        if t in ("true", "on", "yes", "1"):
            return True
        if t in ("false", "off", "no", "0"):
            return False
        return None
    if kind == "choice":
        t = str(v).strip().lower()
        return t if t in lo else None
    if kind == "hours":
        items = v if isinstance(v, (list, tuple)) else re.split(r"[;\s,]+", str(v).strip(" []"))
        try:
            hrs = sorted({int(float(x)) for x in items if str(x).strip() != ""})
        except ValueError:
            return None
        return hrs if all(0 <= h <= 23 for h in hrs) and len(hrs) <= 12 else None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if key in ("sl_atr", "tp_atr") and x == 0:
        return 0.0
    if not (lo <= x <= hi):
        return None
    return int(x) if kind == "int" else round(x, 3)


def validate_policy(raw: dict) -> dict:
    """Keep only known keys with valid, in-bounds values (anything else is dropped)."""
    out = {}
    for k, v in (raw or {}).items():
        k = str(k).strip().lower()
        if k in POLICY_MENU:
            c = _coerce(k, v)
            if c is not None:
                out[k] = c
    return out


def policy_side(p: dict, rec: dict, unproven: set) -> tuple[str | None, str]:
    """The decision rule shared by live trading and challenger evaluation. Returns (side or None, why not)."""
    votes = rec.get("votes") or {}
    src = p.get("decision_source", "vote")
    if src != "vote":                          # the RL bandit or the ML meta-model picks among all strategies
        pick = rec.get(src) or {}
        side = pick.get("side")
        if not side:
            return None, f"{src} chose to stay flat"
    else:
        if len(votes) < 2:
            return None, "fewer than 2 valid active AIs"
        n = {s: sum(d == s for d in votes.values()) for s in ("BUY", "SELL")}
        need = max(2, min(int(p.get("min_votes", 2)), len(votes)))
        side = None
        for s, o in (("BUY", "SELL"), ("SELL", "BUY")):
            if n[s] >= need and n[s] > n[o]:
                side = s
        if not side and p.get("allow_lone"):
            for s, o in (("BUY", "SELL"), ("SELL", "BUY")):
                if n[s] == 1 and n[o] == 0:
                    side = s
        if not side:
            return None, f"no majority (BUY {n['BUY']} SELL {n['SELL']} of {len(votes)}, need {need})"
    if p.get("trend_filter") == "with_d1" and rec.get("trend") and rec["trend"] != side:
        return None, f"{side} against the D1 trend (champion trend filter)"
    atr = float(rec.get("atr") or 0)
    if p.get("max_spread_atr") and atr > 0 and float(rec.get("spread") or 0) / atr > p["max_spread_atr"]:
        return None, "spread / ATR above the champion's limit"
    if (int(rec.get("time") or 0) // 3600) % 24 in (p.get("block_server_hours") or []):
        return None, "blocked server hour (champion setting)"
    agree = [a for a, d in votes.items() if d == side]
    if p.get("min_prob_edge"):
        sign = 1 if side == "BUY" else -1
        edges = [sign * (pr["up"] - pr["down"]) if (pr := (rec.get("probs") or {}).get(a)) else 0.0 for a in agree]
        if mean(edges) < p["min_prob_edge"]:
            return None, f"probability edge {mean(edges):.2f} below the champion's {p['min_prob_edge']}"
    if p.get("skip_unproven_only"):
        cited = {s for a in agree for s in (rec.get("strats") or {}).get(a, [])}
        if cited and cited <= unproven:
            return None, "only unproven strategies cited (champion setting)"
    return side, ""


def geo_key(p: dict, rec: dict) -> str:
    sl = p.get("sl_atr") or float(rec.get("sl_atr") or 1.5)
    tp = p.get("tp_atr") or float(rec.get("tp_atr") or 3.0)
    return f"{float(sl):g}/{float(tp):g}"


def parse_challenger(text: str):
    """'CHALLENGER: key=value, key=value | reason' -> (overrides, reason) or None."""
    m = re.findall(r"^[\s\*\-#]*CHALLENGER\s*[:\-]\s*\**\s*(.*)$", text or "", re.I | re.M)
    if not m:
        return None
    raw = m[-1].strip().strip("*").strip()
    if not raw or raw.upper().startswith("NONE"):
        return None
    params, _, reason = raw.partition("|")
    pairs = dict(re.findall(r"([A-Za-z_]+)\s*=\s*(\[[^\]]*\]|[^,|]+)", params))
    ov = validate_policy({k: v.strip() for k, v in pairs.items()})
    return (ov, reason.strip()[:300]) if ov else None


# --------------------------------------------------------------------------------------------
class LedgerTampered(Exception):
    pass


class Ledger:
    """Append-only JSON-lines ledger; every line carries the SHA-256 of the previous one."""

    def __init__(self, path: Path):
        self.path = path
        self.entries: list[dict] = []
        self.last_hash = "0" * 64
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self._load()

    @staticmethod
    def _digest(prev: str, entry: dict) -> str:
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
                if rec.get("prev") != prev or self._digest(prev, rec.get("e", {})) != rec.get("h"):
                    raise LedgerTampered(f"ledger hash chain broken at line {n} ({self.path})")
                prev = rec["h"]
                self.entries.append(rec["e"])
        self.last_hash = prev

    def append(self, kind: str, **data) -> dict:
        entry = {"t": kind, "ts": round(time.time(), 3), **data}
        h = self._digest(self.last_hash, entry)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"e": entry, "prev": self.last_hash, "h": h}, ensure_ascii=False) + "\n")
        self.last_hash = h
        self.entries.append(entry)
        return entry


# --------------------------------------------------------------------------------------------
@dataclass
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float


def read_bars(path: Path, drop_forming: bool = True) -> list[Bar]:
    if not path.exists():
        return []
    bars = []
    for line in path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()[1:]:
        p = line.strip().split(",")
        if len(p) < 5:
            continue
        try:
            bars.append(Bar(int(p[0]), float(p[1]), float(p[2]), float(p[3]), float(p[4])))
        except ValueError:
            continue
    bars.sort(key=lambda b: b.time)
    return bars[:-1] if drop_forming and bars else bars


def atr_from_bars(bars: list[Bar], period: int = 14) -> float:
    if len(bars) < period + 1:
        return 0.0
    trs = [max(b.high, p.close) - min(b.low, p.close) for p, b in zip(bars[-period - 1:-1], bars[-period:])]
    return sum(trs) / period


def simulate(direction: str, entry: float, sl: float, tp: float, bars: list[Bar], spread: float,
             horizon: int):
    """Virtual trade over a fixed number of bars (kept for compatibility; grading uses simulate_window)."""
    if not bars:
        return None
    return simulate_window(direction, entry, sl, tp, bars, spread,
                           bars[0].time + horizon * _bar_len(bars), _bar_len(bars))


def _bar_len(bars: list[Bar]) -> int:
    return (bars[1].time - bars[0].time) if len(bars) > 1 else 900


def simulate_window(direction: str, entry: float, sl: float, tp: float, bars: list[Bar], spread: float,
                    end_time: int, bar_len: int):
    """Virtual trade on bid bars from bars[0] until end_time. BUY exits on bid, SELL exits on ask (bid+spread).
    Returns (outcome, R) or None while the window is not complete."""
    risk = abs(entry - sl)
    if risk <= 0 or not bars:
        return None
    last = None
    for b in bars:
        if b.time >= end_time:
            break
        if direction == "BUY":
            hit_sl, hit_tp = b.low <= sl, b.high >= tp
        else:
            hit_sl, hit_tp = b.high + spread >= sl, b.low + spread <= tp
        if hit_sl:                      # both in one bar -> assume the stop (conservative)
            return "SL", -1.0
        if hit_tp:
            return "TP", abs(tp - entry) / risk
        last = b
    if bars[-1].time + bar_len < end_time:
        return None
    if last is None:
        return "TIME", 0.0
    exit_ = last.close if direction == "BUY" else last.close + spread
    return "TIME", (exit_ - entry) / risk * (1 if direction == "BUY" else -1)


def first_touch(ref: float, dist: float, bars: list[Bar], horizon: int):
    if not bars:
        return None
    return first_touch_window(ref, dist, bars, bars[0].time + horizon * _bar_len(bars), _bar_len(bars))


def first_touch_window(ref: float, dist: float, bars: list[Bar], end_time: int, bar_len: int):
    """Which of ref+dist / ref-dist does the bid touch first before end_time?
    'up' | 'down' | 'neither' | 'ambiguous' (both in one bar) | None (window still open)."""
    if dist <= 0:
        dist = abs(ref) * 0.001 or 0.0001
    for b in bars:
        if b.time >= end_time:
            break
        up, dn = b.high >= ref + dist, b.low <= ref - dist
        if up and dn:
            return "ambiguous"
        if up:
            return "up"
        if dn:
            return "down"
    if not bars or bars[-1].time + bar_len < end_time:
        return None
    return "neither"


def normalize_levels(direction: str, entry: float, sl: float, tp: float, atr: float,
                     sl_atr: float = 1.5, tp_atr: float = 3.0) -> tuple[float, float]:
    """Force sane SL/TP so nobody can game R with a 1-pip stop or a 50-ATR target."""
    if atr <= 0:
        atr = abs(entry) * 0.001 or 0.0001
    sign = 1 if direction == "BUY" else -1
    d_sl = (entry - sl) * sign if sl else 0
    d_tp = (tp - entry) * sign if tp else 0
    if not (0.5 * atr <= d_sl <= 3.0 * atr):
        d_sl = sl_atr * atr
    if not (0.5 * atr <= d_tp <= 6.0 * atr):
        d_tp = tp_atr * atr
    return entry - sign * d_sl, entry + sign * d_tp


def brier_skill(probs: dict | None, first: str | None) -> float | None:
    """Multi-class Brier score relative to the uniform forecast: 2/3 - sum (p_i - o_i)^2."""
    if not probs or first not in ("up", "down", "neither"):
        return None
    return 2 / 3 - sum((probs.get(k, 0.0) - (1.0 if k == first else 0.0)) ** 2 for k in ("up", "down", "neither"))


BIAS_DEFAULT_P = {"BULLISH": 0.6, "BEARISH": 0.4, "NEUTRAL": 0.5}


def _new_ai() -> dict:
    return {"calls": 0, "holds": 0, "trades": [], "info": [], "bias": [], "preds": 0, "errors": 0,
            "models": {}, "last_model": "", "recent": [], "recent_err": [], "model_change": None}


def _vote_value(dec: str, rb: float, rs: float) -> float:
    return rb if dec == "BUY" else rs if dec == "SELL" else 0.0


# --------------------------------------------------------------------------------------------
class Brain:
    def __init__(self, state_dir: Path, ai_names: list[str], cfg: dict | None = None):
        self.state_dir = Path(state_dir)
        self.cfg = {**DEFAULT_LEARNING, **(cfg or {})}
        self.ais = list(ai_names)
        self.ledger = Ledger(self.state_dir / "ledger.jsonl")
        self._cache = None
        self.events: list[str] = []          # champion/challenger changes for the bridge to log
        self._market_dir: Path | None = None
        self._meta = {"n": -1, "w": None}
        if not any(e["t"] == "strategy" for e in self.ledger.entries):
            for name, desc in SEED_STRATEGIES.items():
                self.ledger.append("strategy", name=name, action="add", desc=desc, by="seed",
                                   status="unproven" if name in UNPROVEN_SEEDS else "active")
            self.ledger.append("migration", name="unproven_seeds")
        if not any(e["t"] == "migration" and e.get("name") == "unproven_seeds" for e in self.ledger.entries):
            table = self.strategy_table()
            for name in UNPROVEN_SEEDS:
                if table.get(name, {}).get("status") == "active":
                    self._append("strategy", name=name, action="demote", status="unproven",
                                 reason="no supporting evidence (research notes): half size until proven")
            self._append("migration", name="unproven_seeds")

    def _append(self, kind, **data):
        self._cache = None
        return self.ledger.append(kind, **data)

    # ---------------------------------------------------------------- scores (recomputed on every replay)
    def cost_price(self, p: dict) -> float:
        sym = norm_symbol(p.get("symbol", ""))
        for k, v in (self.cfg.get("commission_price") or {}).items():
            nk = norm_symbol(k)
            if nk and sym.startswith(nk):
                return float(v)
        return self.cfg["commission_atr"] * float(p.get("atr", 0) or 0)

    def net_r(self, p: dict, r: float) -> float:
        risk = abs(float(p.get("entry", 0)) - float(p.get("sl", 0)))
        return r - (self.cost_price(p) / risk if risk > 0 else 0.0)

    def decision_score(self, p: dict, g: dict) -> float:
        if p.get("decision") not in ("BUY", "SELL"):
            return 0.0
        return self.net_r(p, float(g.get("r", 0.0))) - self.cfg["tau_r"]

    def ref_scores(self, p: dict, g: dict) -> tuple[float, float]:
        """Net decision scores of a default-geometry BUY and SELL for one request."""
        risk = float(p.get("sl_atr", 1.5)) * float(p.get("atr", 0) or 0)
        cost = self.cost_price(p) / risk if risk > 0 else 0.0
        return (float(g["r_buy"]) - cost - self.cfg["tau_r"], float(g["r_sell"]) - cost - self.cfg["tau_r"])

    def bias_score(self, b: dict, g: dict) -> float | None:
        move = float(g.get("move", 0.0))
        if move == 0:
            return None
        p = b.get("p_up")
        if p is None:
            p = BIAS_DEFAULT_P.get(b.get("bias", "NEUTRAL"), 0.5)
        y = 1.0 if move > 0 else 0.0
        return self.cfg["bias_scale"] * (1 - 4 * (float(p) - y) ** 2)

    # ---------------------------------------------------------------- replay (single source of truth)
    def stats(self) -> dict:
        if self._cache is not None:
            return self._cache
        c = self.cfg
        ai = {a: _new_ai() for a in self.ais}
        strategies: dict[str, dict] = {}
        ever_tried: set[str] = set()
        preds: dict[str, dict] = {}
        biases: dict[str, dict] = {}
        trades: list[tuple] = []       # (prediction, grade, score) for graded BUY/SELL of every name
        graded: list[tuple] = []       # (prediction, grade, score) for every graded non-ref prediction
        refs: dict[str, dict] = {}     # request id -> both-direction outcome
        votes: dict[str, dict] = {}    # name -> {request id: decision}
        spreads: dict[tuple, list] = {}
        last_dec: dict[str, str] = {}
        requests: dict[str, dict] = {}  # request id -> votes, probs, strategies, trend, outcomes by geometry
        challengers: dict[str, dict] = {}
        champion = None
        champion_hist: list = []

        def rq(rid):
            return requests.setdefault(rid, {"votes": {}, "probs": {}, "strats": {}, "out": {}, "trend": None})
        watchlist = None
        last_research = ""
        decisions: list[str] = []

        for e in self.ledger.entries:
            t = e["t"]
            if t == "strategy":
                ever_tried.add(e["name"])
                s = strategies.setdefault(e["name"], {"since": e["ts"], "desc": "", "by": ""})
                if e["action"] in ("add", "revive"):
                    s.update(status=e.get("status", "probation"), desc=e.get("desc", s["desc"]),
                             by=e.get("by", ""), since=e["ts"])
                else:
                    s["status"] = e.get("status", s.get("status"))
            elif t == "challenger":
                if e["action"] == "add":
                    challengers[e["id"]] = {"id": e["id"], "params": e["params"], "by": e.get("by", ""),
                                            "reason": e.get("reason", ""), "ts": e["ts"], "status": "active"}
                elif e["id"] in challengers:
                    challengers[e["id"]].update(status=e.get("status", "retired"), note=e.get("reason", ""))
            elif t == "features":
                rq(e.get("req", "")).update(regime=e.get("regime", ""), feats=e.get("feats") or {},
                                            strat=e.get("strat") or {}, vote=e.get("vote"), ai=e.get("ai") or {},
                                            bandit=e.get("bandit") or {}, meta=e.get("meta") or {})
            elif t == "champion":
                champion = dict(e["params"])
                champion_hist.append({"ts": e["ts"], "params": champion, "from": e.get("from", ""),
                                      "reason": e.get("reason", "")})
            elif t == "prediction":
                p = dict(e)
                preds[e["id"]] = p
                if p["decision"] == "BOTH":
                    hour = (int(p.get("server_time", 0)) // 3600) % 24
                    spreads.setdefault((p["symbol"], hour), []).append(float(p.get("spread", 0)))
                    rq(p.get("req", "")).update(ts=e["ts"], time=int(p.get("server_time", 0)), symbol=p["symbol"],
                                                spread=float(p.get("spread", 0)), atr=float(p.get("atr", 0) or 0),
                                                sl_atr=float(p.get("sl_atr", 1.5)), tp_atr=float(p.get("tp_atr", 3.0)),
                                                bs=int(p.get("bar_seconds", 900)),
                                                hb=int(p.get("horizon_bars") or c["horizon_bars"]))
                    continue
                if p["ai"] == "_trend":
                    rq(p.get("req", ""))["trend"] = p["decision"]
                elif p["ai"] in self.ais and p["decision"] != "ERROR":
                    r_ = rq(p.get("req", ""))
                    r_["votes"][p["ai"]] = p["decision"]
                    if p.get("probs"):
                        r_["probs"][p["ai"]] = p["probs"]
                    r_["strats"][p["ai"]] = p.get("strategies", [])
                a = ai.setdefault(p["ai"], _new_ai())
                a["preds"] += 1
                a["recent_err"].append(p["decision"] == "ERROR")
                if p.get("model"):
                    if a["last_model"] and p["model"] != a["last_model"]:
                        a["model_change"] = (a["last_model"], p["model"], a["preds"])
                    a["models"][p["model"]] = a["models"].get(p["model"], 0) + 1
                    a["last_model"] = p["model"]
                if p["decision"] == "ERROR":
                    a["errors"] += 1
                else:
                    votes.setdefault(p["ai"], {})[p.get("req", "")] = p["decision"]
            elif t == "grade":
                p = preds.get(e["id"])
                if not p:
                    continue
                p["graded"] = e
                if p["decision"] == "BOTH":
                    r_ = rq(p.get("req", ""))
                    r_["out"][f"{float(p.get('sl_atr', 1.5)):g}/{float(p.get('tp_atr', 3.0)):g}"] = \
                        (float(e["r_buy"]), float(e["r_sell"]))
                    for k, v in (e.get("geo") or {}).items():
                        r_["out"][k] = (float(v[0]), float(v[1]))
                    rb, rs = self.ref_scores(p, e)
                    refs[p.get("req", "")] = {"rb": rb, "rs": rs, "first": e.get("first"), "symbol": p["symbol"],
                                              "cycle": int(p.get("cycle") or 0), "server_time": int(p["server_time"]),
                                              "bar_seconds": int(p.get("bar_seconds", 900))}
                    continue
                if p["decision"] == "ERROR" or e.get("outcome") == "ERROR":
                    continue                      # old ledgers: ERROR used to cost points; now an abstention
                a = ai.setdefault(p["ai"], _new_ai())
                score = self.decision_score(p, e)
                a["calls"] += 1
                a["holds"] += p["decision"] == "HOLD"
                a["recent"].append(p["decision"])
                info = brier_skill(p.get("probs"), e.get("first"))
                if info is not None:
                    a["info"].append(info)
                graded.append((p, e, score))
                if p["decision"] in ("BUY", "SELL"):
                    trades.append((p, e, score))
            elif t == "bias":
                biases[e["id"]] = dict(e)
            elif t == "bias_grade":
                b = biases.get(e["id"])
                if not b:
                    continue
                b["graded"] = e
                sc = self.bias_score(b, e)
                if sc is not None:
                    ai.setdefault(b["ai"], _new_ai())["bias"].append(sc)
            elif t == "decision":
                decisions.append(e["decision"])
                last_dec[e.get("symbol", "")] = e["decision"]
                votes.setdefault(ENSEMBLE + "_all", {})[e.get("req", "")] = \
                    e["decision"] if e["decision"] in ("BUY", "SELL") else "HOLD"
            elif t == "watchlist":
                watchlist = e["symbols"]
            elif t == "research":
                last_research = e["date"]

        # ---- episodes: merge overlapping same-direction calls on correlated instruments
        def span(p):
            st = int(p.get("t0") or p.get("server_time", 0))
            return st, st + int(p.get("horizon_bars") or c["horizon_bars"]) * int(p.get("bar_seconds", 900))

        per_ai, per_model, per_sym, per_strat, per_combo = [], [], [], [], []
        for p, g, score in trades:
            st, en = span(p)
            ck = cluster_key(p["symbol"], p["decision"])
            per_ai.append(((p["ai"], ck), st, en, score))
            per_model.append(((p["ai"], p.get("model") or "?", ck), st, en, score))
            per_sym.append(((p["ai"], p["symbol"], p["decision"]), st, en, score))
            if p["ai"].startswith("_") or "@" in p["ai"]:
                continue
            used = sorted(s for s in p.get("strategies", []) if s in strategies and g["ts"] >= strategies[s]["since"])
            for s in used:
                per_strat.append(((s, ck), st, en, score))
            if len(used) >= 2:
                per_combo.append((("+".join(used), ck), st, en, score))

        for ep in build_episodes(per_ai):
            ai.setdefault(ep["key"][0], _new_ai())["trades"].append(ep["value"])
        by_model: dict[tuple, list] = {}
        for ep in build_episodes(per_model):
            by_model.setdefault(ep["key"][:2], []).append(ep["value"])
        symbols: dict[str, dict[str, list]] = {}
        for ep in build_episodes(per_sym):
            a_, sym, _ = ep["key"]
            symbols.setdefault(sym, {}).setdefault(a_, []).append(ep["value"])
        for s in strategies.values():
            s["samples"] = []
        for ep in build_episodes(per_strat):
            strategies[ep["key"][0]]["samples"].append(ep["value"])
        combos: dict[str, list] = {}
        for ep in build_episodes(per_combo):
            combos.setdefault(ep["key"][0], []).append(ep["value"])

        # ---- adaptive layer: every arm (strategies, stacked arms, AI vote) and the bandit / meta picks,
        #      graded per request, per regime and per family
        import adaptive as A
        arm_items, armreg_items, fam_items, src_items = [], [], [], []
        for r in requests.values():
            if not r.get("out") or "strat" not in r:
                continue
            st0 = int(r.get("time", 0))
            en = st0 + int(r.get("hb", c["horizon_bars"])) * int(r.get("bs", 900))
            for arm, side in A.all_candidates(r["strat"], r.get("vote")).items():
                sc = self._side_score(r, side)
                if sc is not None:
                    ck = cluster_key(r.get("symbol", ""), side)
                    arm_items.append(((arm, ck), st0, en, sc))
                    armreg_items.append(((arm, r.get("regime", ""), ck), st0, en, sc))
                    fam_items.append(((A.FAMILY.get(arm, "?"), ck), st0, en, sc))
            for src in ("bandit", "meta"):
                side = (r.get(src) or {}).get("side")
                sc = self._side_score(r, side) if side else None
                if sc is not None:
                    src_items.append(((src, cluster_key(r.get("symbol", ""), side)), st0, en, sc))
        arms: dict[str, list] = {}
        for ep in build_episodes(arm_items):
            arms.setdefault(ep["key"][0], []).append(ep["value"])
        arms_reg: dict[tuple, list] = {}
        for ep in build_episodes(armreg_items):
            arms_reg.setdefault(ep["key"][:2], []).append(ep["value"])
        families: dict[str, list] = {}
        for ep in build_episodes(fam_items):
            families.setdefault(ep["key"][0], []).append(ep["value"])
        src_streams: dict[str, list] = {}
        for ep in build_episodes(src_items):
            src_streams.setdefault(ep["key"][0], []).append(ep["value"])

        self._cache = {
            "arms": arms, "arms_reg": arms_reg, "families": families, "src_streams": src_streams,
            "ai": ai, "strategies": strategies, "combos": combos, "symbols": symbols, "by_model": by_model,
            "pending": {k: v for k, v in preds.items() if "graded" not in v and v["decision"] != "ERROR"},
            "pending_bias": {k: v for k, v in biases.items() if "graded" not in v},
            "watchlist": watchlist, "last_research": last_research, "decisions": decisions,
            "ever_tried": len(ever_tried), "refs": refs, "votes": votes, "graded": graded,
            "spreads": spreads, "last_dec": last_dec, "ids": set(preds),
            "requests": requests, "challengers": challengers, "champion": champion, "champion_hist": champion_hist,
        }
        return self._cache

    def _summ(self, vals):
        return summarize(vals, self.cfg["prior_sd"], self.cfg["sd_floor"])

    # ---------------------------------------------------------------- scoreboard & weights (bridge only)
    def board(self) -> dict[str, dict]:
        c, st = self.cfg, self.stats()
        out = {}
        for name in self.ais:
            a = st["ai"].get(name, _new_ai())
            ep = self._summ(a["trades"])
            shadow = clamp(1 + ep["n"] * ep["mean"] / (ep["n"] + c["shadow_k"]), c["weight_min"], c["weight_max"])
            recent = a["recent"][-40:]
            out[name] = {
                "calls": a["calls"], "episodes": ep["n"], "net_r": round(ep["mean"], 3),
                "total": round(sum(a["trades"]), 2), "t": round(ep["t"], 2), "p_edge": round(ep["p_pos"], 3),
                "info": round(mean(a["info"]), 3), "info_n": len(a["info"]),
                "bias": round(mean(a["bias"]), 3), "bias_n": len(a["bias"]),
                "errors": a["errors"], "error_rate": round(a["errors"] / a["preds"], 3) if a["preds"] else 0.0,
                "hold_rate": round(sum(d == "HOLD" for d in recent) / len(recent), 3) if recent else 0.0,
                "coverage": round(1 - a["holds"] / a["calls"], 3) if a["calls"] else 0.0,
                "shadow_weight": round(shadow, 3),
                "weight": 1.0 if c["weighting"] == "equal" else round(shadow, 3),
                "benched": ep["n"] >= c["bench_min_episodes"] and prob_below(ep, c["bench_edge"]) >= c["bench_prob"],
                "model": a["last_model"],
            }
        active = [n for n in out if not out[n]["benched"]]
        for n in sorted(out, key=lambda k: out[k]["net_r"], reverse=True):
            if len(active) >= 2:
                break
            if out[n]["benched"]:
                out[n]["benched"] = False
                active.append(n)
        return out

    def _stream(self, name) -> dict:
        ep = self._summ(self.stats()["ai"].get(name, _new_ai())["trades"])
        return {"episodes": ep["n"], "net_r": round(ep["mean"], 3), "total": round(ep["mean"] * ep["n"], 2),
                "t": round(ep["t"], 2), "p_edge": round(ep["p_pos"], 3)}

    def baseline_table(self) -> dict[str, dict]:
        """The ensemble, live fills and drought slice vs null baselines, all graded identically, in episodes."""
        out = {name: self._stream(name) for name in SYSTEM_STREAMS + BASELINES}
        out["_flat"] = {"episodes": 0, "net_r": 0.0, "total": 0.0, "t": 0.0, "p_edge": 0.5}
        return out

    def geometry_table(self) -> dict[str, dict]:
        """Each AI's calls graded with the decision-timeframe stops vs the same calls with H1 stops/horizon."""
        return {name: {"base": self._stream(name), "h1": self._stream(f"{name}@H1")} for name in self.ais}

    def model_table(self) -> dict[str, dict]:
        out = {}
        for (name, model), vals in self.stats()["by_model"].items():
            if name.startswith("_") or "@" in name:
                continue
            ep = self._summ(vals)
            out[f"{name}/{model}"] = {"episodes": ep["n"], "net_r": round(ep["mean"], 3), "t": round(ep["t"], 2)}
        return out

    def drought(self) -> int:
        n = 0
        for d in reversed(self.stats()["decisions"]):
            if d in ("BUY", "SELL"):
                break
            n += 1
        return n

    def strategy_table(self) -> dict[str, dict]:
        c = self.cfg
        out = {}
        for name, s in self.stats()["strategies"].items():
            smp = s.get("samples", [])
            sm = self._summ(smp)
            cus = 0.0
            for x in smp:
                cus = max(0.0, cus - (x - c["cusum_k"]))
            out[name] = {"status": s.get("status", "probation"), "desc": s["desc"], "n": sm["n"],
                         "avg_r": round(sm["mean"], 3), "t": round(sm["t"], 2), "p_pos": round(sm["p_pos"], 3),
                         "post_r": round(sm["post_mean"], 4), "cusum": round(cus, 2),
                         "recent_r": round(mean(smp[-20:]), 3)}
        return out

    # ---------------------------------------------------------------- monitoring (humans only)
    def alerts(self) -> list[str]:
        c, st = self.cfg, self.stats()
        out = []
        for name in self.ais:
            a = st["ai"].get(name, _new_ai())
            rec = a["recent"][-c["hold_alert_calls"]:]
            if len(rec) >= c["hold_alert_calls"]:
                hr = sum(d == "HOLD" for d in rec) / len(rec)
                if hr >= c["hold_alert_rate"]:
                    out.append(f"{name} answered HOLD on {hr:.0%} of its last {len(rec)} graded calls")
            err = a["recent_err"][-50:]
            if len(err) >= 20 and sum(err) / len(err) >= c["error_alert_rate"]:
                out.append(f"{name} failed {sum(err)}/{len(err)} recent calls (login, quota or CLI update?)")
            mc = a["model_change"]
            if mc and a["preds"] - mc[2] < 50:
                out.append(f"{name} model changed {mc[0]} -> {mc[1]} (results are tracked per model)")
        dry = self.drought()
        if dry >= c["no_trade_alert"]:
            out.append(f"{dry} decisions in a row without a trade - check HOLD rates and whether this market "
                       f"simply has no edge (not trading can be correct)")
        return out

    # ---------------------------------------------------------------- analytics (humans only)
    def climatology(self) -> dict[str, float]:
        """Walk-forward base-rate forecast per symbol, scored like the AIs: request id -> Brier skill."""
        counts: dict[str, dict] = {}
        out = {}
        for req, r in sorted(self.stats()["refs"].items(), key=lambda kv: kv[1]["server_time"]):
            cnt = counts.setdefault(r["symbol"], {"up": 1, "down": 1, "neither": 1})
            if r["first"] in ("up", "down", "neither"):
                tot = sum(cnt.values())
                out[req] = brier_skill({k: v / tot for k, v in cnt.items()}, r["first"])
                cnt[r["first"]] += 1
        return out

    def calibration(self, name: str, bins: int = 5) -> list[dict]:
        rows = [{"n": 0, "p": 0.0, "hit": 0} for _ in range(bins)]
        for p, g, _ in self.stats()["graded"]:
            if p["ai"] != name or not p.get("probs") or g.get("first") not in ("up", "down", "neither"):
                continue
            for k in ("up", "down"):
                pr = p["probs"][k]
                b = rows[min(int(pr * bins), bins - 1)]
                b["n"] += 1
                b["p"] += pr
                b["hit"] += g["first"] == k
        return [{"bin": f"{i / bins:.1f}-{(i + 1) / bins:.1f}", "n": r["n"],
                 "forecast": round(r["p"] / r["n"], 3) if r["n"] else None,
                 "observed": round(r["hit"] / r["n"], 3) if r["n"] else None} for i, r in enumerate(rows)]

    def permutation_test(self, name: str, n_perm: int = 1000, seed: int = 7) -> dict:
        """Within-cycle shuffle of a voter's BUY/SELL/HOLD across the symbols of the same cycle (TradingAgents
        #1630): does the voter pick the RIGHT symbols/directions, or would any assignment do as well?"""
        st = self.stats()
        votes = st["votes"].get(ENSEMBLE + "_all" if name == ENSEMBLE else name, {})
        groups: dict = {}
        for req, dec in votes.items():
            r = st["refs"].get(req)
            if r:
                key = r["cycle"] or r["server_time"] // max(r["bar_seconds"], 1)
                groups.setdefault(key, []).append((dec, r["rb"], r["rs"]))
        obs = sum(_vote_value(*x) for g in groups.values() for x in g)
        multi = [g for g in groups.values() if len(g) >= 2]
        res = {"calls": sum(len(g) for g in groups.values()), "cycles": len(multi), "obs": round(obs, 2), "p": None}
        if not multi:
            return res
        fixed = obs - sum(_vote_value(*x) for g in multi for x in g)
        rng, ge = random.Random(seed), 0
        for _ in range(n_perm):
            s = fixed
            for g in multi:
                ds = [x[0] for x in g]
                rng.shuffle(ds)
                s += sum(_vote_value(d, x[1], x[2]) for d, x in zip(ds, g))
            ge += s >= obs - 1e-12
        res["p"] = round((ge + 1) / (n_perm + 1), 4)
        return res

    def error_pairs(self) -> dict[str, dict]:
        """How often two AIs make the SAME mistake (correlated errors make 2-of-3 weaker than it looks)."""
        by: dict[str, dict] = {}
        for p, g, score in self.stats()["graded"]:
            if p["ai"] in self.ais and p["decision"] in ("BUY", "SELL"):
                by.setdefault(p["ai"], {})[p.get("req", "")] = (p["decision"], score)
        out = {}
        for i, a in enumerate(self.ais):
            for b in self.ais[i + 1:]:
                common = set(by.get(a, {})) & set(by.get(b, {}))
                wrong = [r for r in common if by[a][r][1] < 0 and by[b][r][1] < 0]
                out[f"{a}-{b}"] = {"both_traded": len(common), "both_wrong": len(wrong),
                                   "same_side_when_both_wrong": round(mean(by[a][r][0] == by[b][r][0] for r in wrong), 3)
                                   if wrong else None}
        return out

    def direction_bias(self) -> dict:
        st = self.stats()
        firsts = [r["first"] for r in st["refs"].values() if r["first"] in ("up", "down")]
        out = {"market_up_share": round(mean(f == "up" for f in firsts), 3) if firsts else None}
        for name in self.ais:
            ds = [d for d in st["votes"].get(name, {}).values() if d in ("BUY", "SELL")]
            out[name] = round(mean(d == "BUY" for d in ds), 3) if ds else None
        return out

    def splits(self) -> dict:
        """Mean decision score per call (overlapping, not independent) split by D1 trend agreement, by input
        variant (charts+numbers vs numbers only) and by own-record feedback on/off; info score vs climatology."""
        st = self.stats()
        trend = st["votes"].get("_trend", {})
        clim = self.climatology()
        out: dict = {}
        for name in self.ais + [ENSEMBLE]:
            rows: dict = {}
            for p, g, score in st["graded"]:
                if p["ai"] != name:
                    continue
                v = p.get("variant") or "?"
                d = rows.setdefault("variant:" + v, {"n": 0, "score": [], "info": []})
                fbk = "feedback:" + (p.get("feedback") or "?")
                if p.get("feedback"):
                    f_ = rows.setdefault(fbk, {"n": 0, "score": [], "info": []})
                    f_["n"] += 1
                    if p["decision"] in ("BUY", "SELL"):
                        f_["score"].append(score)
                    inf_ = brier_skill(p.get("probs"), g.get("first"))
                    if inf_ is not None and p.get("req") in clim:
                        f_["info"].append(inf_ - clim[p["req"]])
                d["n"] += 1
                info = brier_skill(p.get("probs"), g.get("first"))
                if info is not None and p.get("req") in clim:
                    d["info"].append(info - clim[p["req"]])
                if p["decision"] in ("BUY", "SELL"):
                    d["score"].append(score)
                    td = trend.get(p.get("req", ""))
                    if td:
                        k = "with_d1_trend" if td == p["decision"] else "against_d1_trend"
                        rows.setdefault(k, {"n": 0, "score": [], "info": []})["score"].append(score)
            out[name] = {k: {"trades": len(v["score"]), "score": round(mean(v["score"]), 3),
                             "info_vs_climatology": round(mean(v["info"]), 3) if v["info"] else None}
                         for k, v in rows.items()}
        return out

    def info_vs_climatology(self, name: str) -> float | None:
        clim = self.climatology()
        diffs = [brier_skill(p.get("probs"), g.get("first")) - clim[p["req"]]
                 for p, g, _ in self.stats()["graded"]
                 if p["ai"] == name and p.get("req") in clim and brier_skill(p.get("probs"), g.get("first")) is not None]
        return round(mean(diffs), 4) if diffs else None

    # ---------------------------------------------------------------- record calls
    @staticmethod
    def feedback_on(req_id: str) -> bool:
        """Own-record feedback A/B: on for half of the requests, chosen by a hash (independent of the charts A/B)."""
        return int(hashlib.sha256(f"{req_id}|feedback".encode()).hexdigest(), 16) % 2 == 0

    def _common(self, req: dict) -> dict:
        common = dict(req=req["id"], symbol=req["symbol"], market_key=req.get("market_key", file_key(req["symbol"])),
                      server_time=int(float(req.get("server_time", 0) or 0)),
                      bar_seconds=int(float(req.get("bar_seconds", 900) or 900)),
                      horizon_bars=int(float(req.get("horizon_bars") or self.cfg["horizon_bars"])),
                      tf=req.get("tf") or "M15", cycle=int(float(req.get("cycle") or 0)))
        if req.get("t0"):
            common["t0"] = int(float(req["t0"]))
        if req.get("variant"):
            common["variant"] = req["variant"]
        if req.get("feedback"):
            common["feedback"] = req["feedback"]
        return common

    def record_calls(self, req: dict, answers: dict[str, dict], market_dir: Path | None = None):
        """answers: {ai: {"decision","confidence","sl","tp","strategies","probs","model",...}}
        Stored BEFORE any outcome is known. Baselines, the both-direction reference and H1 shadows too."""
        c = self.cfg
        if market_dir is not None:
            self._market_dir = Path(market_dir)
        bid, ask = float(req.get("bid", 0)), float(req.get("ask", 0))
        atr, atr_h1 = float(req.get("atr", 0) or 0), float(req.get("atr_h1", 0) or 0)
        known = self.strategy_table()
        common = self._common(req)
        for name, a in answers.items():
            dec = a["decision"]
            pid = f"{req['id']}:{name}"
            extra = {k: a[k] for k in ("model", "answer_sha", "prompt_sha", "urls") if a.get(k)}
            if dec == "ERROR":
                self._append("prediction", id=pid, ai=name, decision="ERROR",
                             error=str(a.get("error", ""))[:200], **common, **extra)
                continue
            self._record_one(pid, name, dec, a, bid, ask, atr, req, known, common, extra)
            if dec in ("BUY", "SELL") and c["shadow_h1"] and atr_h1 > 0 and common["bar_seconds"] < 3600:
                self._record_one(f"{pid}@H1", f"{name}@H1", dec, {}, bid, ask, atr_h1,
                                 {"sl_atr": c["shadow_sl_atr"], "tp_atr": c["shadow_tp_atr"]}, {},
                                 {**common, "bar_seconds": 3600, "tf": "H1"}, {})
        if c["baselines"] and bid > 0 and ask > 0:
            self._record_baselines(req, bid, ask, atr, market_dir, common)

    def _record_one(self, pid, name, dec, a, bid, ask, atr, req, known, common, extra):
        entry = ask if dec == "BUY" else bid if dec == "SELL" else (bid + ask) / 2
        sl, tp = float(a.get("sl", 0.0) or 0.0), float(a.get("tp", 0.0) or 0.0)
        if dec in ("BUY", "SELL"):
            sl, tp = normalize_levels(dec, entry, sl, tp, atr, float(req.get("sl_atr", 1.5)),
                                      float(req.get("tp_atr", 3.0)))
        strats = [s for s in a.get("strategies", []) if known.get(s, {}).get("status") in LIVE_STATUSES]
        rec = dict(id=pid, ai=name, decision=dec, confidence=int(a.get("confidence", 0) or 0), entry=entry,
                   sl=sl, tp=tp, ref=bid, spread=max(ask - bid, 0.0), atr=atr, strategies=strats[:3],
                   sl_atr=float(req.get("sl_atr", 1.5)), tp_atr=float(req.get("tp_atr", 3.0)), **common, **extra)
        if a.get("probs"):
            rec["probs"] = a["probs"]
        self._append("prediction", **rec)

    def _record_baselines(self, req, bid, ask, atr, market_dir, common):
        self._append("prediction", id=f"{req['id']}:_ref", ai="_ref", decision="BOTH", ref=bid,
                     spread=max(ask - bid, 0.0), atr=atr, sl_atr=float(req.get("sl_atr", 1.5)),
                     tp_atr=float(req.get("tp_atr", 3.0)), **common)
        rnd = "BUY" if int(hashlib.sha256(str(req["id"]).encode()).hexdigest(), 16) % 2 == 0 else "SELL"
        picks = {"_random": rnd}
        if market_dir is not None:
            d1 = read_bars(Path(market_dir) / f"{common['market_key']}_D1.csv")
            if len(d1) >= 20:
                sma = sum(b.close for b in d1[-20:]) / 20
                picks["_trend"] = "BUY" if d1[-1].close > sma else "SELL"
        for name, dec in picks.items():
            self._record_one(f"{req['id']}:{name}", name, dec, {}, bid, ask, atr, req, {}, common, {})

    def record_fill(self, req: dict, fill: dict) -> bool:
        """A real fill reported by the EA (fill.txt) -> '_live' stream graded from the fill on."""
        pid = f"{req['id']}:_live"
        if pid in self.stats()["ids"]:
            return False
        dec = str(fill.get("dir", "")).upper()
        if dec not in ("BUY", "SELL"):
            return False
        entry, sl, tp = float(fill["price"]), float(fill.get("sl", 0) or 0), float(fill.get("tp", 0) or 0)
        bid, ask = float(req.get("bid", 0) or 0), float(req.get("ask", 0) or 0)
        spread = max(ask - bid, 0.0)
        expected = ask if dec == "BUY" else bid
        risk = abs(entry - sl)
        slip = (entry - expected) * (1 if dec == "BUY" else -1)
        common = self._common(req)
        common["t0"] = int(float(fill.get("time", 0) or common.get("t0", 0)))
        self._append("prediction", id=pid, ai="_live", decision=dec, entry=entry, sl=sl, tp=tp,
                     ref=entry - spread if dec == "BUY" else entry, spread=spread, atr=float(req.get("atr", 0) or 0),
                     strategies=[], fixed_entry=True, lots=float(fill.get("lots", 0) or 0),
                     ticket=str(fill.get("ticket", "")), slip=round(slip, 8),
                     slip_r=round(slip / risk, 4) if risk > 0 else 0.0, **common)
        return True

    # ---------------------------------------------------------------- grading (real prices only)
    def _window(self, p: dict, load) -> dict | None:
        c = self.cfg
        key = p.get("market_key") or file_key(p["symbol"])
        hb = int(p.get("horizon_bars") or c["horizon_bars"])
        bs = int(p.get("bar_seconds", 900))
        t0 = int(p.get("t0") or 0)
        if t0:
            m1 = load(key, "M1")
            if m1 and m1[0].time <= t0:
                bars = [b for b in m1 if b.time >= t0]
                if not bars:
                    return None
                shift = 0.0
                if p["decision"] in ("BUY", "SELL") and not p.get("fixed_entry"):
                    new_entry = bars[0].open + (p["spread"] if p["decision"] == "BUY" else 0.0)
                    shift = new_entry - p["entry"]
                return {"bars": bars, "bar_len": 60, "end": t0 + hb * bs, "entry": p.get("entry", 0) + shift,
                        "sl": p.get("sl", 0) + shift, "tp": p.get("tp", 0) + shift,
                        "ref": p.get("ref", 0) if p.get("fixed_entry") else bars[0].open}
        tfb = load(key, p.get("tf") or "M15")
        start = int(p["server_time"]) - int(p["server_time"]) % bs
        return {"bars": [b for b in tfb if b.time >= start], "bar_len": bs, "end": start + hb * bs,
                "entry": p.get("entry", 0), "sl": p.get("sl", 0), "tp": p.get("tp", 0),
                "ref": p.get("ref", p.get("entry", 0))}

    def grade_pending(self, market_dir: Path) -> int:
        st, c = self.stats(), self.cfg
        cache: dict = {}

        def load(key, tf):
            if (key, tf) not in cache:
                cache[(key, tf)] = read_bars(Path(market_dir) / f"{key}_{tf}.csv")
            return cache[(key, tf)]

        graded = 0
        for pid, p in list(st["pending"].items()):
            dec = p["decision"]
            if dec == "HOLD" and not p.get("probs"):
                self._append("grade", id=pid, outcome="HOLD", r=0.0, points=0.0, first=None)
                graded += 1
                continue
            w = self._window(p, load)
            if not w or not w["bars"]:
                continue
            dist = c["prob_k_atr"] * float(p.get("atr", 0) or 0)
            win = (w["bars"], w["end"], w["bar_len"])
            if dec == "BOTH":
                d_sl = float(p.get("sl_atr", 1.5)) * float(p["atr"] or 0) or abs(w["ref"]) * 0.0015
                d_tp = float(p.get("tp_atr", 3.0)) * float(p["atr"] or 0) or abs(w["ref"]) * 0.003
                be, se = w["ref"] + p["spread"], w["ref"]
                rb = simulate_window("BUY", be, be - d_sl, be + d_tp, w["bars"], p["spread"], w["end"], w["bar_len"])
                rs = simulate_window("SELL", se, se + d_sl, se - d_tp, w["bars"], p["spread"], w["end"], w["bar_len"])
                ft = first_touch_window(w["ref"], dist, *win)
                if not rb or not rs or ft is None:
                    continue
                geo = {}
                atr_ = float(p["atr"] or 0)
                for sl_m, tp_m in self.geometries_needed():
                    key = f"{sl_m:g}/{tp_m:g}"
                    if atr_ <= 0 or key == f"{float(p.get('sl_atr', 1.5)):g}/{float(p.get('tp_atr', 3.0)):g}":
                        continue
                    gb = simulate_window("BUY", be, be - sl_m * atr_, be + tp_m * atr_, w["bars"], p["spread"],
                                         w["end"], w["bar_len"])
                    gs = simulate_window("SELL", se, se + sl_m * atr_, se - tp_m * atr_, w["bars"], p["spread"],
                                         w["end"], w["bar_len"])
                    if gb and gs:
                        geo[key] = [round(clamp(gb[1], -1.2, 6.0), 3), round(clamp(gs[1], -1.2, 6.0), 3)]
                extra = {"geo": geo} if geo else {}
                self._append("grade", id=pid, outcome="REF", r_buy=round(clamp(rb[1], -1.2, 6.0), 3),
                             r_sell=round(clamp(rs[1], -1.2, 6.0), 3), first=ft, **extra)
                graded += 1
                continue
            first = None
            if p.get("probs"):
                first = first_touch_window(w["ref"], dist, *win)
                if first is None:
                    continue
            if dec in ("BUY", "SELL"):
                res = simulate_window(dec, w["entry"], w["sl"], w["tp"], w["bars"], p["spread"], w["end"], w["bar_len"])
                if not res:
                    continue
                outcome, r = res
                r = clamp(r, -1.2, 6.0)
                net = self.net_r(p, r)
                self._append("grade", id=pid, outcome=outcome, r=round(r, 3), r_net=round(net, 3),
                             points=round(net - c["tau_r"], 3), first=first)
            else:
                self._append("grade", id=pid, outcome="HOLD", r=0.0, points=0.0, first=first)
            graded += 1
        graded += self._grade_biases(market_dir)
        if graded:
            self.update_strategy_status()
            self.update_challengers()
        return graded

    def _grade_biases(self, market_dir: Path) -> int:
        n = 0
        for bid, b in list(self.stats()["pending_bias"].items()):
            d1 = read_bars(Path(market_dir) / f"{b['market_key']}_D1.csv", drop_forming=False)
            later = [x for x in d1 if x.time > b["d1_bar_time"]]
            day = [x for x in d1 if x.time == b["d1_bar_time"]]
            if not later or not day:
                continue
            move = day[0].close - b["entry"]
            sc = self.bias_score(b, {"move": move})
            self._append("bias_grade", id=bid, move=round(move, 6), points=round(sc or 0.0, 3))
            n += 1
        return n

    def track_symbols(self) -> list[str]:
        st = self.stats()
        syms = {p["symbol"] for p in st["pending"].values()} | {b["symbol"] for b in st["pending_bias"].values()}
        return sorted(syms)

    # ---------------------------------------------------------------- strategies: posterior / FDR / CUSUM
    def update_strategy_status(self):
        c = self.cfg
        table = self.strategy_table()
        m = max(self.stats()["ever_tried"], 1)
        active = [n for n, s in table.items() if s["status"] == "active"]
        cands = sorted((1 - phi(s["t"]), n) for n, s in table.items()
                       if s["status"] in ("probation", "unproven") and s["n"] >= c["promote_min_episodes"])
        k = 0
        for i, (pv, _) in enumerate(cands, 1):
            if pv <= c["fdr_q"] * i / m:
                k = i
        fdr_pass = {n for _, n in cands[:k]}
        for name, s in table.items():
            if s["status"] in ("probation", "unproven") and s["n"] >= c["promote_min_episodes"]:
                if s["p_pos"] >= c["promote_prob"] and name in fdr_pass:
                    self._append("strategy", name=name, action="promote", status="active",
                                 reason=f"{s['n']} episodes avg {s['avg_r']:+.2f}R, P(edge>0)={s['p_pos']:.2f}")
                elif 1 - s["p_pos"] >= c["retire_prob"]:
                    self._append("strategy", name=name, action="retire", status="retired",
                                 reason=f"{s['status']} failed: {s['n']} episodes avg {s['avg_r']:+.2f}R")
            elif s["status"] == "active" and s["cusum"] > c["cusum_h"] and len(active) > 2:
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"CUSUM {s['cusum']:.1f} > {c['cusum_h']} ({s['n']} episodes)")
                active.remove(name)

    # ---------------------------------------------------------------- decision (equal weights by default)
    def decide(self, req: dict, answers: dict[str, dict], record: bool = True) -> dict:
        view = self.adaptive_view(req, answers, record) if record else None
        d = self._decide(req, answers, view)
        if record:
            self._append("decision", req=req.get("id", ""), symbol=req.get("symbol", ""), decision=d["decision"],
                         mode=d.get("mode", "normal"))
            if d["decision"] in ("BUY", "SELL") and float(req.get("bid", 0)) > 0:
                name = "_drought" if d.get("mode") == "drought" else ENSEMBLE
                self._record_one(f"{req['id']}:{name}", name, d["decision"], {"sl": d["sl"], "tp": d["tp"]},
                                 float(req["bid"]), float(req["ask"]), float(req.get("atr", 0)), req, {},
                                 self._common(req), {"mult": d["mult"]})
        return d

    def lean_of(self, a: dict) -> str:
        if a.get("lean") in ("BUY", "SELL"):
            return a["lean"]
        pr = a.get("probs")
        if pr:
            gap = pr.get("up", 0) - pr.get("down", 0)
            if gap >= self.cfg["lean_prob_gap"]:
                return "BUY"
            if gap <= -self.cfg["lean_prob_gap"]:
                return "SELL"
        return "NONE"

    def _drought_trade(self, req, answers, board, active):
        c = self.cfg
        for side, opp in (("BUY", "SELL"), ("SELL", "BUY")):
            leads = [a for a in active if answers[a]["decision"] == side
                     and answers[a].get("confidence", 0) >= c["drought_lead_conf"]]
            support = [a for a in active if a not in leads and (answers[a]["decision"] == side or
                       (answers[a]["decision"] == "HOLD" and self.lean_of(answers[a]) == side))]
            against = [a for a in active if answers[a]["decision"] == opp or
                       (answers[a]["decision"] == "HOLD" and self.lean_of(answers[a]) == opp)]
            if leads and len(leads) + len(support) >= 2 and not against:
                return side, leads, support
        return None

    def spread_check(self, req: dict) -> str:
        """'' or the reason the current spread is abnormal for this symbol and hour."""
        c = self.cfg
        try:
            spread = float(req["ask"]) - float(req["bid"])
            hour = (int(float(req.get("server_time", 0))) // 3600) % 24
        except (KeyError, ValueError):
            return ""
        hist = sorted(self.stats()["spreads"].get((req.get("symbol", ""), hour), []))
        if len(hist) < c["spread_median_min"]:
            return ""
        med = hist[len(hist) // 2]
        if med > 0 and spread > c["spread_median_mult"] * med:
            return f"spread {spread:.6g} > {c['spread_median_mult']:g}x the {hour:02d}h median {med:.6g}"
        return ""

    def _decide(self, req: dict, answers: dict[str, dict], view: dict | None = None) -> dict:
        c = self.cfg
        board = self.board()
        table = self.strategy_table()
        none = {"decision": "NONE", "sl": 0, "tp": 0, "mult": 1.0, "mode": "normal"}
        active = [a for a in answers if a in board and not board[a]["benched"] and answers[a]["decision"] != "ERROR"]
        if len(active) < 2:
            return {**none, "reason": "fewer than 2 valid active AIs"}
        champ = self.champion_params()
        rec = {"votes": {a: answers[a]["decision"] for a in active},
               "probs": {a: answers[a]["probs"] for a in active if answers[a].get("probs")},
               "strats": {a: answers[a].get("strategies", []) for a in active},
               "trend": self.stats()["votes"].get("_trend", {}).get(req.get("id", "")),
               "spread": float(req.get("ask", 0)) - float(req.get("bid", 0)), "atr": float(req.get("atr", 0) or 0),
               "time": int(float(req.get("server_time", 0) or 0)),
               "bandit": (view or {}).get("bandit") or {}, "meta": (view or {}).get("meta") or {}}
        side_w = {s: sum(board[a]["weight"] for a in active if answers[a]["decision"] == s) for s in ("BUY", "SELL")}
        side, why = policy_side(champ, rec, {n for n, s in table.items() if s["status"] == "unproven"})
        if side and champ["decision_source"] == "vote" and c["weighting"] != "equal" and \
                side_w[side] <= side_w["SELL" if side == "BUY" else "BUY"]:
            side, why = None, "weighted vote does not support the majority"
        mode = "normal"
        dry = self.drought()
        if not side and c["drought_decisions"] and dry >= c["drought_decisions"]:
            dt_ = self._drought_trade(req, answers, board, active)
            if dt_:
                side, mode = dt_[0], "drought"
        if not side:
            return {**none, "reason": why}
        bad_spread = self.spread_check(req)
        if bad_spread:
            return {**none, "reason": f"{side} majority vetoed: {bad_spread}"}
        agree = [a for a in active if answers[a]["decision"] == side]
        entry = float(req["ask"] if side == "BUY" else req["bid"])
        wsum = sum(board[a]["weight"] for a in agree) or 1.0
        sl = tp = 0.0
        if champ.get("sl_atr") or champ.get("tp_atr") or not agree:   # fixed geometry (or no AI levels to use)
            sl, tp = normalize_levels(side, entry, 0, 0, float(req.get("atr", 0)),
                                      champ.get("sl_atr") or float(req.get("sl_atr", 1.5)),
                                      champ.get("tp_atr") or float(req.get("tp_atr", 3.0)))
        else:
            for a in agree:
                s_, t_ = normalize_levels(side, entry, answers[a].get("sl", 0), answers[a].get("tp", 0),
                                          float(req.get("atr", 0)), float(req.get("sl_atr", 1.5)),
                                          float(req.get("tp_atr", 3.0)))
                sl += s_ * board[a]["weight"] / wsum
                tp += t_ * board[a]["weight"] / wsum
        # size: fixed risk; adjustments only go DOWN
        notes = []
        cited = {s for a in agree for s in answers[a].get("strategies", []) if s in table}
        used = {s for s in cited if table[s]["n"] >= 5}
        post = sum(table[s]["post_r"] for s in used) / len(used) if used else 0.0
        hi = min(c["max_risk_mult"], HARD_MAX_RISK_MULT)
        mult = clamp(1 + 3 * min(post, 0.0), c["min_risk_mult"], hi)     # posterior -0.1R/episode -> 0.7x
        if cited and all(table[s]["status"] == "unproven" for s in cited):
            mult = min(mult, c["unproven_mult"])
            notes.append("only unproven strategies cited")
        if agree and all(answers[a].get("urls") for a in agree) and \
                self.stats()["last_dec"].get(req.get("symbol", ""), "NONE") not in ("BUY", "SELL"):
            mult *= c["web_flip_mult"]
            notes.append("web-driven flip from flat")
        if mode == "drought":
            mult = min(mult, c["drought_risk_mult"])
        src = champ["decision_source"]
        if src == "bandit" and float(rec["bandit"].get("p_edge", 0)) < 0.8:
            mult = min(mult, c["explore_mult"])
            notes.append(f"bandit exploring ({rec['bandit'].get('arm')})")
        elif src == "meta" and float(rec["meta"].get("pred", 0)) < 0.15:
            mult = min(mult, c["explore_mult"])
            notes.append("meta-model edge small")
        mult = clamp(mult, 0.1, hi)
        digits = int(float(req.get("digits", 5)))
        reason = f"{side} {len(agree)}/{len(active)} (equal weights)" if c["weighting"] == "equal" else \
            f"{side} {len(agree)}/{len(active)} weight {side_w[side]:.2f}"
        if champ["decision_source"] != "vote":
            pick = rec[champ["decision_source"]]
            reason = f"{side} by {champ['decision_source']} ({pick.get('arm')}, regime {(view or {}).get('regime')})"
        if mode == "drought":
            reason = f"DROUGHT slice after {dry} no-trade decisions: {side} by " + ", ".join(agree)
        if used:
            reason += " | strategies " + ", ".join(f"{s}({table[s]['avg_r']:+.2f}R n{table[s]['n']})" for s in sorted(used))
        if notes:
            reason += " | size down: " + "; ".join(notes)
        return {"decision": side, "sl": round(sl, digits), "tp": round(tp, digits), "mult": round(mult, 2),
                "reason": reason, "mode": mode}

    # ---------------------------------------------------------------- champion / challenger
    def champion_params(self) -> dict:
        return {**default_policy(self.cfg["min_votes"]), **(self.stats()["champion"] or {})}

    def challenger_full(self, cid: str) -> dict:
        return {**self.champion_params(), **self.stats()["challengers"][cid]["params"]}

    def active_challengers(self) -> list[str]:
        return [k for k, v in self.stats()["challengers"].items() if v["status"] in ("active", "ready")]

    def geometries_needed(self) -> set[tuple[float, float]]:
        out = set()
        for p in [self.champion_params()] + [self.challenger_full(c) for c in self.active_challengers()]:
            if p.get("sl_atr") or p.get("tp_atr"):
                out.add((float(p.get("sl_atr") or 1.5), float(p.get("tp_atr") or 3.0)))
        return out

    def _side_score(self, rec: dict, side: str, p: dict | None = None) -> float | None:
        """Net decision score of taking `side` on a logged request (geometry from p, else the request default)."""
        p = p or {}
        out = (rec.get("out") or {}).get(geo_key(p, rec))
        if out is None:
            return None
        sl_m = float(p.get("sl_atr") or rec.get("sl_atr") or 1.5)
        risk = sl_m * float(rec.get("atr") or 0)
        cost = self.cost_price({"symbol": rec.get("symbol", ""), "atr": rec.get("atr", 0)}) / risk if risk > 0 else 0.0
        return (out[0] if side == "BUY" else out[1]) - cost - self.cfg["tau_r"]

    def policy_score(self, p: dict, rec: dict, unproven: set) -> float | None:
        """Net decision score of policy p on one logged request (None = outcome for its geometry unknown)."""
        side, _ = policy_side(p, rec, unproven)
        if not side:
            return 0.0
        return self._side_score(rec, side, p)

    # ---------------------------------------------------------------- adaptive layer (adaptive.py)
    def meta_samples(self) -> list[tuple[list[float], float]]:
        """(candidate vector, net R) for every graded request with features: the meta-model's training set.
        Only outcomes already known are here, so a fit made now is walk-forward by construction."""
        import adaptive as A
        out = []
        for r in self.stats()["requests"].values():
            if not r.get("out") or "strat" not in r or not r.get("feats"):
                continue
            for arm, side in A.all_candidates(r["strat"], r.get("vote")).items():
                y = self._side_score(r, side)
                if y is not None:
                    out.append((A.candidate_vector(r["feats"], arm, side, r.get("ai") or {}, r["strat"]), y))
        return out

    def meta_weights(self) -> list[float] | None:
        import adaptive as A
        samples = self.meta_samples()
        if len(samples) < self.cfg["meta_min_samples"]:
            return None
        if len(samples) - self._meta["n"] >= 25 or self._meta["w"] is None:   # refit every 25 new samples
            self._meta = {"n": len(samples), "w": A.fit_ridge(samples, self.cfg["meta_l2"])}
        return self._meta["w"]

    def adaptive_view(self, req: dict, answers: dict[str, dict], record: bool = True) -> dict | None:
        """Features, regime, strategy signals, AI vote, the bandit's and the meta-model's picks - recorded in the
        ledger BEFORE the outcome exists (so they are graded forward like everything else)."""
        import adaptive as A
        if self._market_dir is None:
            return None
        key = req.get("market_key") or file_key(req.get("symbol", ""))
        h1 = read_bars(self._market_dir / f"{key}_H1.csv")
        d1 = read_bars(self._market_dir / f"{key}_D1.csv")
        f = A.compute_features(h1, d1, (int(float(req.get("server_time", 0) or 0)) // 3600) % 24,
                               int(float(req.get("digits", 5) or 5)), req.get("symbol", ""))
        if not f:
            return None
        regime = A.regime_of(f)
        strat = A.strategy_signals(f)
        valid = {a: x for a, x in answers.items() if a in self.ais and x.get("decision") != "ERROR"}
        vote, _ = policy_side(default_policy(self.cfg["min_votes"]),
                              {"votes": {a: x["decision"] for a, x in valid.items()}}, set())
        edges = [x["probs"]["up"] - x["probs"]["down"] for x in valid.values() if x.get("probs")]
        ai = {"edge": round(mean(edges), 4), "buy": sum(x["decision"] == "BUY" for x in valid.values()),
              "sell": sum(x["decision"] == "SELL" for x in valid.values())}
        cands = A.all_candidates(strat, vote)
        st = self.stats()
        bandit = A.bandit_choice(str(req.get("id", "")), cands, regime, st["arms_reg"], st["arms"],
                                 self.cfg["prior_sd"], self.cfg["sd_floor"], st["families"])
        meta = A.meta_choice(self.meta_weights(), f, cands, ai, self.cfg["meta_margin"], strat)
        view = {"regime": regime, "feats": {k: v for k, v in f.items() if not k.startswith("_")}, "strat": strat,
                "vote": vote, "ai": ai, "bandit": bandit, "meta": meta}
        if record:
            self._append("features", req=req.get("id", ""), symbol=req.get("symbol", ""), **view)
        return view

    def seed_adaptive_challengers(self) -> list[str]:
        """Once: put the RL bandit and the ML meta-model up as challengers to the AI vote (shadow, forward-only)."""
        if not self.cfg["seed_adaptive_challengers"] or \
                any("decision_source" in ch["params"] for ch in self.stats()["challengers"].values()):
            return []
        out = []
        for src, why in (("bandit", "RL contextual bandit over the strategy library + AI vote, per regime"),
                         ("meta", "ML meta-model: predicted net R per candidate from regime, trend and AI probabilities")):
            cid = self.add_challenger({"decision_source": src}, by="system", reason=why)
            if cid:
                out.append(cid)
        return out

    def arms_table(self) -> dict[str, dict]:
        st = self.stats()
        out = {}
        for arm, vals in sorted(st["arms"].items()):
            s_ = self._summ(vals)
            regs = {reg: round(mean(v), 3) for (a, reg), v in st["arms_reg"].items() if a == arm}
            out[arm] = {"episodes": s_["n"], "net_r": round(s_["mean"], 3), "p_edge": round(s_["p_pos"], 3),
                        "by_regime": regs}
        for fam, vals in sorted(st["families"].items()):
            s_ = self._summ(vals)
            out[f"family:{fam}"] = {"episodes": s_["n"], "net_r": round(s_["mean"], 3), "p_edge": round(s_["p_pos"], 3)}
        for src in ("bandit", "meta"):
            s_ = self._summ(st["src_streams"].get(src, []))
            out[f"_{src}"] = {"episodes": s_["n"], "net_r": round(s_["mean"], 3), "p_edge": round(s_["p_pos"], 3)}
        return out

    def evaluate_challenger(self, cid: str) -> dict:
        """Forward-only, paired with the champion on the same requests; daily sums of the difference."""
        st = self.stats()
        ch = st["challengers"][cid]
        full, champ = self.challenger_full(cid), self.champion_params()
        unproven = {n for n, s in self.strategy_table().items() if s["status"] == "unproven"}
        days: dict[int, float] = {}
        tot_c = tot_p = 0.0
        tr_c = tr_p = n_diff = 0
        for rec in st["requests"].values():
            if not rec["out"] or rec.get("ts", 0) < ch["ts"]:
                continue
            sc, sp = self.policy_score(full, rec, unproven), self.policy_score(champ, rec, unproven)
            if sc is None or sp is None:
                continue
            day = int(rec.get("time", 0)) // 86400
            days[day] = days.get(day, 0.0) + sc - sp
            tot_c += sc
            tot_p += sp
            tr_c += sc != 0.0
            tr_p += sp != 0.0
            n_diff += abs(sc - sp) > 1e-12
        vals = list(days.values())
        k = len(vals)
        m = mean(vals)
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (k - 1)) if k > 1 else 0.0
        t = m / (sd / math.sqrt(k)) if k > 1 and sd > 0 else (0.0 if m == 0 else math.copysign(99.0, m))
        n_tried = max(len(st["challengers"]), 1)
        return {"id": cid, "days": k, "diff_per_day": round(m, 3), "t": round(t, 2), "requests_differ": n_diff,
                "challenger_total": round(tot_c, 2), "champion_total": round(tot_p, 2),
                "challenger_trades": tr_c, "champion_trades": tr_p,
                "t_needed": round(inv_phi(1 - self.cfg["challenger_alpha"] / n_tried), 2)}

    def update_challengers(self) -> list[str]:
        """Promote a clear winner, retire clear losers / stale ones. Returns a log of what changed."""
        c, log = self.cfg, []
        for cid in self.active_challengers():
            if self.challenger_full(cid) == self.champion_params():
                self._append("challenger", id=cid, action="retire", status="retired", reason="same as the champion now")
                log.append(f"{cid} retired: same as champion")
                continue
            ev = self.evaluate_challenger(cid)
            if ev["days"] < c["challenger_min_days"]:
                continue
            if ev["t"] >= ev["t_needed"] and ev["diff_per_day"] > 0 and ev["requests_differ"] >= c["challenger_min_diff"]:
                if c["auto_promote"]:
                    log.append(self.promote_challenger(cid, ev))
                elif self.stats()["challengers"][cid]["status"] == "active":
                    self._append("challenger", id=cid, action="ready", status="ready",
                                 reason=f"beats champion: t {ev['t']} >= {ev['t_needed']} over {ev['days']} days")
                    log.append(f"{cid} ready for --promote")
            elif ev["t"] <= c["challenger_retire_t"]:
                self._append("challenger", id=cid, action="retire", status="retired",
                             reason=f"worse than champion: t {ev['t']} over {ev['days']} days")
                log.append(f"{cid} retired: worse")
            elif ev["days"] >= c["challenger_max_days"]:
                self._append("challenger", id=cid, action="retire", status="retired",
                             reason=f"no clear difference after {ev['days']} days (t {ev['t']})")
                log.append(f"{cid} retired: no clear difference")
        self.events.extend(log)
        return log

    def add_challenger(self, params: dict, by: str = "human", reason: str = "") -> str | None:
        ov = validate_policy(params)
        if not ov:
            return None
        full = {**self.champion_params(), **ov}
        if full == self.champion_params() or any(self.challenger_full(x) == full for x in self.active_challengers()):
            return None
        if len(self.active_challengers()) >= self.cfg["max_challengers"]:
            return None
        cid = f"c{len(self.stats()['challengers']) + 1}"
        self._append("challenger", id=cid, action="add", params=ov, by=by, reason=reason[:300])
        return cid

    def promote_challenger(self, cid: str, ev: dict | None = None) -> str:
        full = self.challenger_full(cid)
        ev = ev or self.evaluate_challenger(cid)
        self._append("challenger", id=cid, action="promote", status="promoted",
                     reason=f"t {ev['t']} (needed {ev['t_needed']}) over {ev['days']} days, "
                            f"{ev['diff_per_day']:+.3f}R/day vs champion")
        self._append("champion", params=full, **{"from": cid}, reason=f"promoted {cid}")
        return f"{cid} PROMOTED to champion: {self.stats()['challengers'][cid]['params']}"

    def retire_challenger(self, cid: str, reason: str = "retired by hand") -> bool:
        if self.stats()["challengers"].get(cid, {}).get("status") not in ("active", "ready"):
            return False
        self._append("challenger", id=cid, action="retire", status="retired", reason=reason)
        return True

    def revert_champion(self) -> dict:
        """Undo the last promotion (back to the previous champion, or the defaults)."""
        hist = self.stats()["champion_hist"]
        prev = hist[-2]["params"] if len(hist) >= 2 else default_policy(self.cfg["min_votes"])
        self._append("champion", params=prev, **{"from": "revert"}, reason="reverted by hand")
        return prev

    def champion_text(self, with_eval: bool = True) -> str:
        champ = self.champion_params()
        base = default_policy(self.cfg["min_votes"])
        changed = {k: v for k, v in champ.items() if v != base.get(k)}
        lines = [f"  CHAMPION (live settings): {changed or 'defaults'}"]
        for cid, ch in self.stats()["challengers"].items():
            if ch["status"] not in ("active", "ready"):
                continue
            line = f"  {cid} [{ch['status']}] {ch['params']} by {ch['by']}"
            if with_eval:
                ev = self.evaluate_challenger(cid)
                line += (f" | {ev['days']} days, {ev['diff_per_day']:+.3f}R/day vs champion, t {ev['t']} "
                         f"(needs {ev['t_needed']}), trades {ev['challenger_trades']} vs {ev['champion_trades']}")
            lines.append(line)
        return "\n".join(lines)

    def menu_text(self) -> str:
        out = []
        for k, (kind, lo, hi, desc) in POLICY_MENU.items():
            rng = f"{lo}-{hi}" if kind in ("int", "float") else ("|".join(lo) if kind == "choice" else kind)
            out.append(f"  {k} ({rng}): {desc}")
        return "\n".join(out)

    # ---------------------------------------------------------------- texts for humans (NOT for AI prompts)
    def scoreboard_text(self) -> str:
        lines = []
        for name, b in sorted(self.board().items(), key=lambda kv: kv[1]["net_r"], reverse=True):
            lines.append(f"  {name:8s} {b['episodes']:4d} episodes  net {b['net_r']:+.3f}R/ep (t {b['t']:+.2f}, "
                         f"P(edge>0) {b['p_edge']:.2f}) | prob {b['info']:+.3f} (n{b['info_n']}) | "
                         f"bias {b['bias']:+.3f} (n{b['bias_n']}) | trades {b['coverage'] * 100:.0f}% of calls | "
                         f"errors {b['error_rate'] * 100:.0f}% | w {b['weight']:.2f} (shadow {b['shadow_weight']:.2f})"
                         f"{' | BENCHED' if b['benched'] else ''} | {b['model'] or '?'}")
        return "\n".join(lines)

    def baselines_text(self) -> str:
        return "\n".join(f"  {n:10s} {b['episodes']:4d} episodes  net {b['net_r']:+.3f}R/ep  total {b['total']:+.2f}R "
                         f"(t {b['t']:+.2f})" for n, b in self.baseline_table().items())

    def analytics_text(self, n_perm: int = 1000) -> str:
        out = ["PERMUTATION TEST (shuffle each voter's calls across the symbols of the same cycle; "
               "small p = it picks the right symbols/directions, not just any)"]
        for name in self.ais + [ENSEMBLE]:
            r = self.permutation_test(name, n_perm)
            out.append(f"  {name:10s} calls {r['calls']:5d}  cycles with >=2 symbols {r['cycles']:4d}  "
                       f"sum {r['obs']:+.2f}R  p = {r['p'] if r['p'] is not None else 'n/a (needs >=2 symbols)'}")
        out.append("PROBABILITY FORECASTS vs CLIMATOLOGY (walk-forward base rates; > 0 = better than base rates)")
        for name in self.ais:
            out.append(f"  {name:10s} {self.info_vs_climatology(name)}")
        out.append("CALIBRATION (P_UP and P_DOWN pooled: forecast vs observed frequency)")
        for name in self.ais:
            cells = [f"{r['bin']}: {r['forecast']}->{r['observed']} (n{r['n']})" for r in self.calibration(name) if r["n"]]
            out.append(f"  {name:10s} " + ("; ".join(cells) or "no data"))
        out.append("CORRELATED ERRORS (when both are wrong, how often on the same side? ~1.0 = they fail together)")
        for k, v in self.error_pairs().items():
            out.append(f"  {k:16s} {v}")
        out.append(f"DIRECTION BIAS (share of BUY calls vs share of up-first outcomes): {self.direction_bias()}")
        out.append("H1 GEOMETRY SHADOW (same calls, H1 stops and horizon)")
        for name, g in self.geometry_table().items():
            out.append(f"  {name:10s} decision TF {g['base']['episodes']} ep {g['base']['net_r']:+.3f}R  |  "
                       f"H1 {g['h1']['episodes']} ep {g['h1']['net_r']:+.3f}R")
        out.append("SPLITS (per call, overlapping - indicative only)")
        for name, rows in self.splits().items():
            out.append(f"  {name:10s} " + "; ".join(f"{k}: {v}" for k, v in sorted(rows.items())))
        out.append("ADAPTIVE LAYER (14 strategies, 3 stacked arms, the AI vote, their families, the RL bandit and the "
                   "ML meta-model, graded per request; net R per episode, by regime)")
        for arm, v in self.arms_table().items():
            out.append(f"  {arm:16s} {v['episodes']:4d} ep  net {v['net_r']:+.3f}R  P(edge>0) {v['p_edge']:.2f}"
                       + (f"  regimes {v['by_regime']}" if v.get("by_regime") else ""))
        out.append(f"  meta-model: {len(self.meta_samples())} training samples, "
                   f"{'active' if self.meta_weights() else 'waiting for ' + str(self.cfg['meta_min_samples'])}")
        live = [p for p in self.stats()["graded"] if p[0]["ai"] == "_live"]
        if live:
            out.append(f"LIVE FILLS: {len(live)} graded, average slippage {mean(p[0].get('slip_r', 0) for p in live):+.3f}R")
        return "\n".join(out)

    def strategies_text(self, with_stats: bool = True) -> str:
        t = self.strategy_table()
        out = []
        for status in LIVE_STATUSES:
            for name, s in sorted(t.items(), key=lambda kv: kv[0]):
                if s["status"] == status:
                    line = f"  [{status.upper()}] {name}: {s['desc']}"
                    if with_stats:
                        line += f"  ({s['n']} episodes, avg {s['avg_r']:+.2f}R, t {s['t']:+.2f})"
                    out.append(line)
        retired = [n for n, s in t.items() if s["status"] == "retired"]
        if retired:
            out.append("  RETIRED (do not use): " + ", ".join(sorted(retired)))
        if with_stats:
            combos = sorted(((k, v) for k, v in self.stats()["combos"].items() if len(v) >= 5),
                            key=lambda kv: mean(kv[1]), reverse=True)[:5]
            if combos:
                out.append("  Stacked combos: " + "; ".join(f"{k} ({len(v)} ep, avg {mean(v):+.2f}R)" for k, v in combos))
        return "\n".join(out)

    def own_record_text(self, ai: str) -> str:
        b = self.board().get(ai)
        if not b or not b["calls"]:
            return "  (no graded calls yet)"
        s = (f"  {b['calls']} graded calls, {b['episodes']} independent trade episodes, average {b['net_r']:+.2f}R "
             f"per episode after costs (t {b['t']:+.2f}). With fewer than ~100 episodes this is mostly noise.\n")
        per = [(sym, v[ai]) for sym, v in self.stats()["symbols"].items() if ai in v]
        if per:
            s += "  by symbol: " + " | ".join(f"{sym} {len(r)} ep avg {mean(r):+.2f}R" for sym, r in per)
        return s

    # ---------------------------------------------------------------- prompt context (kept independent)
    def learning_context(self, ai: str, symbol: str, lessons: str = "", feedback: bool = False) -> str:
        """No scoreboard, no rivals, no shared brief, no scoring formula, no drought pressure.
        feedback=True (A/B test, half of the requests): the AI also sees a compact summary of ITS OWN record."""
        s = "=== CONTEXT ===\n"
        if feedback:
            s += ("YOUR OWN TRACK RECORD (computed by the system from real prices after costs; small samples are "
                  "mostly luck, so do not over-react):\n" + self.own_record_text(ai) + "\n")
        s += ("STRATEGY LIBRARY (cite 1-3 names on the STRATEGIES line when you BUY/SELL; UNPROVEN ones have no "
              "evidence of an edge yet):\n")
        s += self.strategies_text(with_stats=False) + "\n"
        if lessons:
            s += "YOUR OWN NOTES FROM YOUR DAILY REVIEW (unverified, written by you):\n" + lessons[:900] + "\n"
        return s + "=== END CONTEXT ===\n\n"

    def output_extra(self, req: dict | None = None) -> str:
        req = req or {}
        c = self.cfg
        tf = req.get("tf") or "M15"
        h = int(float(req.get("horizon_bars") or c["horizon_bars"]))
        try:
            dg = int(float(req.get("digits", 5)))
            dist = round(c["prob_k_atr"] * float(req.get("atr", 0)), dg)
            bid = round(float(req.get("bid", 0)), dg)
            what = f"{dist} ({c['prob_k_atr']} x ATR({tf})) from the current bid {bid}"
        except (TypeError, ValueError):
            what = f"{c['prob_k_atr']} x ATR({tf}) from the current bid"
        return ("\nADDITIONAL REQUIRED LINES (put them right after TAKE_PROFIT, also when you HOLD):\n"
                f"P_UP: 0-100 = probability the bid first RISES by {what} before falling by the same distance, "
                f"within the next {h} {tf} bars\n"
                f"P_DOWN: 0-100 = probability the bid first FALLS by that distance before rising by it, within "
                f"{h} {tf} bars\n"
                "P_NEITHER: 0-100 = probability neither level is reached in that time  "
                "(P_UP + P_DOWN + P_NEITHER = 100)\n"
                "STRATEGIES: 1-3 names from the strategy library this call is based on, comma separated "
                "(NONE for HOLD)\n"
                "SOURCES: the URLs you used, comma separated (or NONE)\n"
                "Give the probabilities you actually believe. Choose BUY or SELL when you expect the trade to be "
                "profitable after spread and costs, otherwise HOLD.\n")

    # ---------------------------------------------------------------- daily research
    def record_biases(self, date: str, ai: str, biases: dict[str, str], market_dir: Path,
                      p_up: dict[str, float] | None = None, known: list[str] | None = None):
        """known: broker symbol names (watchlist + available) to map 'XAUUSD' back to e.g. 'XAUUSD.m'."""
        p_up = p_up or {}
        names = {norm_symbol(k): k for k in (known or [])}
        for key0, bias in biases.items():
            sym = names.get(norm_symbol(key0)) or next((v for k, v in names.items() if k.startswith(norm_symbol(key0))
                                                        or norm_symbol(key0).startswith(k)), key0)
            pu = p_up.get(key0)
            key = file_key(sym)
            m15 = read_bars(Path(market_dir) / f"{key}_M15.csv", drop_forming=False)
            d1 = read_bars(Path(market_dir) / f"{key}_D1.csv", drop_forming=False)
            if not m15 or len(d1) < 16:
                continue
            extra = {"p_up": pu} if pu is not None else {}
            self._append("bias", id=f"{date}:{ai}:{sym}", ai=ai, symbol=sym, market_key=key, bias=bias,
                         entry=m15[-1].close, d1_bar_time=d1[-1].time, d1_atr=atr_from_bars(d1[:-1]), **extra)

    def apply_research(self, date: str, results: dict[str, dict], available: list[str], current: list[str],
                       max_symbols: int, votes_needed: int) -> dict:
        board = self.board()
        voters = {a: r for a, r in results.items() if r.get("ok") and not board.get(a, {}).get("benched")}
        avail = {norm_symbol(s): s for s in available}

        def resolve(sym):
            n = norm_symbol(sym)
            if n in avail:
                return avail[n]
            for k, v in avail.items():
                if k.startswith(n) and len(n) >= 6:
                    return v
            return None

        def tally(field):
            votes: dict[str, set] = {}
            for a, r in voters.items():
                for s in r.get(field, []):
                    real = resolve(s)
                    if real:
                        votes.setdefault(real, set()).add(a)
            return votes

        log = {"added": [], "removed": [], "strategies": [], "challengers": []}
        wl = list(current)
        for sym, who in sorted(tally("remove").items(), key=lambda kv: -len(kv[1])):
            if sym in wl and len(who) >= votes_needed and len(wl) > 1:
                wl.remove(sym)
                log["removed"].append(f"{sym} ({', '.join(sorted(who))})")
        adds = sorted(tally("add").items(), key=lambda kv: (-len(kv[1]), kv[0]))
        for sym, who in adds:
            if sym not in wl and len(who) >= votes_needed and len(wl) < max_symbols:
                wl.append(sym)
                log["added"].append(f"{sym} ({', '.join(sorted(who))})")
        if wl != current:
            self._append("watchlist", symbols=wl, date=date, added=log["added"], removed=log["removed"])

        table = self.strategy_table()
        retire_votes: dict[str, set] = {}
        for a, r in voters.items():
            for s in r.get("retire", []):
                retire_votes.setdefault(strat_name(s), set()).add(a)
        active_n = sum(1 for s in table.values() if s["status"] == "active")
        for name, who in retire_votes.items():
            st_ = table.get(name, {}).get("status")
            if st_ in LIVE_STATUSES and len(who) >= votes_needed and (st_ != "active" or active_n > 2):
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"research vote ({', '.join(sorted(who))})")
                active_n -= st_ == "active"
                log["strategies"].append(f"retired {name}")
        table = self.strategy_table()
        live = sum(1 for s in table.values() if s["status"] in LIVE_STATUSES)
        prob = sum(1 for s in table.values() if s["status"] == "probation")
        for a, r in voters.items():
            ns = r.get("new_strategy")
            if not ns or live >= self.cfg["max_strategies"] or prob >= self.cfg["max_probation"]:
                continue
            name, desc = strat_name(ns[0]), ns[1].strip()[:400]
            if len(name) < 3 or not desc:
                continue
            cur = table.get(name)
            if cur and cur["status"] in LIVE_STATUSES:
                continue
            self._append("strategy", name=name, action="revive" if cur else "add", status="probation",
                         desc=desc, by=a)
            table[name] = {"status": "probation"}
            live += 1
            prob += 1
            log["strategies"].append(f"{'revived' if cur else 'new'} {name} (by {a}, probation)")
        for a, r in voters.items():           # settings challengers: graded forward-only vs the champion
            ch = r.get("challenger")
            if ch:
                cid = self.add_challenger(ch[0], by=a, reason=ch[1])
                if cid:
                    log["challengers"].append(f"{cid} {ch[0]} (by {a})")
        self._append("research", date=date, ais=sorted(results), changes=log)
        return log


# --------------------------------------------------------------------------------------------
def parse_strategies(text: str) -> list[str]:
    m = re.findall(r"STRATEG(?:Y|IES)\s*[:\-]\s*\**\s*([^\n]*)", text or "", re.I)
    if not m:
        return []
    raw = m[-1].strip().strip("*")
    if raw.upper().startswith("NONE"):
        return []
    return [n for n in (strat_name(x) for x in re.split(r"[,+/;|]", raw)) if n][:3]


def parse_lean(text: str) -> str:
    m = re.findall(r"LEAN\s*[:\-]\s*\**\s*(BUY|SELL|NONE)", text or "", re.I)
    return m[-1].upper() if m else "NONE"


def _num(rx: str, text: str):
    m = re.findall(rx + r"\s*[:=\-]\s*\**\s*([0-9]+(?:[.,][0-9]+)?)\s*%?", text or "", re.I)
    return float(m[-1].replace(",", ".")) if m else None


def parse_probs(text: str) -> dict | None:
    """P_UP / P_DOWN / P_NEITHER as 0-100 or 0-1; returns normalized {'up','down','neither'} or None."""
    up, dn, ne = (_num(r"P[_\s]*UP", text), _num(r"P[_\s]*DOWN", text), _num(r"P[_\s]*NEITHER", text))
    if up is None or dn is None:
        return None
    vals = [up, dn, ne]
    scale = 1.0 if all(v is None or v <= 1.0 for v in vals) and (up + dn + (ne or 0)) <= 1.0001 else 100.0
    up, dn = up / scale, dn / scale
    ne = (ne / scale) if ne is not None else max(0.0, 1.0 - up - dn)
    tot = up + dn + ne
    if tot <= 0 or any(v < 0 for v in (up, dn, ne)):
        return None
    return {"up": round(up / tot, 4), "down": round(dn / tot, 4), "neither": round(ne / tot, 4)}


def extract_urls(text: str) -> list[str]:
    seen, out = set(), []
    for u in URL_RE.findall(text or ""):
        u = u.rstrip(".;:!?")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out[:30]


def _field(text: str, name: str) -> str:
    m = re.findall(rf"^[\s\*\-#]*{name}\s*[:\-]\s*\**\s*(.*)$", text or "", re.I | re.M)
    return m[-1].strip().strip("*").strip() if m else ""


def _symbols(value: str) -> list[str]:
    if not value or value.upper().startswith("NONE"):
        return []
    return [s for s in (norm_symbol(x) for x in re.split(r"[,\s;/]+", value)) if 3 <= len(s) <= 12]


def parse_research(text: str) -> dict:
    """Parse the structured block at the end of a daily research answer."""
    out = {"ok": False, "summary": "", "bias": {}, "p_up": {}, "add": [], "remove": [], "new_strategy": None,
           "retire": [], "lessons": [], "challenger": None}
    if not text or "WATCHLIST_ADD" not in text.upper():
        return out
    out["ok"] = True
    m = re.search(r"MARKET_SUMMARY\s*[:\-]\s*(.*?)(?=^\s*[\*#\-]*\s*BIAS\s*[:\-])", text, re.I | re.S | re.M)
    out["summary"] = (m.group(1).strip() if m else "")[:1500]
    for sym, bias, rest in re.findall(
            r"BIAS\s*[:\-]\s*\**\s*([A-Za-z0-9._]+)\s*=\s*(BULLISH|BEARISH|NEUTRAL)([^\n]*)", text, re.I):
        key = norm_symbol(sym)
        out["bias"][key] = bias.upper()
        p = _num(r"P[_\s]*UP", rest)
        if p is not None:
            out["p_up"][key] = round(clamp(p / 100.0 if p > 1.0 else p, 0.0, 1.0), 4)
    out["add"] = _symbols(_field(text, "WATCHLIST_ADD"))
    out["remove"] = _symbols(_field(text, "WATCHLIST_REMOVE"))
    ns = _field(text, "STRATEGY_NEW")
    if ns and not ns.upper().startswith("NONE") and "|" in ns:
        name, desc = ns.split("|", 1)
        out["new_strategy"] = (name.strip(), desc.strip())
    out["challenger"] = parse_challenger(text)
    rt = _field(text, "STRATEGY_RETIRE")
    if rt and not rt.upper().startswith("NONE"):
        out["retire"] = [strat_name(x) for x in re.split(r"[,;]", rt) if strat_name(x)]
    m = re.search(r"LESSONS\s*[:\-]\s*(.*)$", text, re.I | re.S)
    if m:
        for ln in m.group(1).splitlines():
            if not ln.strip():
                if out["lessons"]:
                    break
                continue
            if re.match(r"\s*(sources?|references?|challenger)\s*:", ln, re.I):
                break
            out["lessons"].append(ln.strip(" -*\t•"))
            if len(out["lessons"]) == 5:
                break
    return out
