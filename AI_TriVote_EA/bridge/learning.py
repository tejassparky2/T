"""
Learning engine for the AI TriVote bridge.

Everything here is computed by the bridge from REAL PRICE DATA exported by the EA.
The AIs only ever send text; nothing they write can change a score:

  * every AI call is stored as a "prediction" in a hash-chained ledger (state/ledger.jsonl)
    at the moment it is made - entry price comes from the EA's bid/ask, not from the AI;
  * predictions are graded later against the actual M15 bars that came AFTER the call
    (virtual trade with spread, SL hit first if a bar touches both = conservative);
  * all scores, weights and strategy statuses are re-derived by replaying the ledger, so there is
    no "score" field anyone could edit; a modified ledger fails the hash check and the bridge stops.

Scoring (v3, from reports/Improving AI TriVote trading system.md):
  * BUY/SELL decision score = R after spread AND commission, minus a small hurdle tau. HOLD = 0.
    No confidence multiplier (it was an improper rule that paid any AI to claim 100%), no LEAN trade,
    no HOLD penalty. ERROR (CLI timeout / quota) is an abstention, tracked as reliability, not points.
  * A separate probability forecast (P_UP / P_DOWN / P_NEITHER for a +-k ATR first touch) is graded with
    a strictly proper multi-class Brier score, in its own stream. Daily bias calls (P_UP of the D1
    close) get their own proper score stream too. Nothing from these streams moves votes or size.
  * Overlapping calls are merged into EPISODES: same AI, same direction, same cluster (all USD legs and
    XAU/XAG count as one USD bet), while an earlier call of that episode is still inside its horizon.
    All statistics (AI records, strategy promotion/retirement, baselines) count episodes, not calls.
  * Votes use EQUAL weights. A shrinkage weight is computed in shadow only, for comparison.
  * Everything is compared with null baselines graded the same way: random entries, a D1 trend rule,
    and never trading.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------------------------
SEED_STRATEGIES = {
    "trend_pullback": "Trade in the D1/H4 trend direction after a pullback to H1 support/resistance or the "
                      "20/50 EMA; enter on an M15 rejection candle.",
    "breakout_retest": "Break of a clear H1/H4 range or key level; enter on the M15 retest of the broken level.",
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
    "news_momentum": "After a high-impact release, trade continuation once the first M15 candle closes beyond "
                     "the pre-news range.",
}

BASELINES = ("_random", "_trend")          # graded like an AI, never vote; "_flat" is 0 by definition
ENSEMBLE = "_ensemble"                     # the bridge's final decision, graded the same way
HARD_MAX_RISK_MULT = 1.0                   # the multiplier may only REDUCE size (P0) - not configurable

DEFAULT_LEARNING = {
    "horizon_bars": 16,          # M15 bars a virtual trade may run (16 = 4 hours; EA closes live trades too)
    "min_votes": 2,              # active AIs that must agree
    # ---- decision score: net R - tau, HOLD = 0
    "tau_r": 0.04,               # hurdle per trade in R
    "commission_atr": 0.05,      # round-trip commission + slippage in ATR(M15) units when no price is set
    "commission_price": {},      # per symbol round-trip cost in PRICE units, e.g. {"EURUSD": 0.00008}
    # ---- probability forecast (proper multi-class Brier score, separate stream)
    "prob_k_atr": 1.5,           # P_UP = bid touches +k*ATR before -k*ATR within the horizon
    "bias_scale": 0.30,          # daily bias: 0.3 * (1 - 4 (p_up - y)^2)
    # ---- statistics
    "sd_floor": 0.5,             # minimum sd of episode R used in the posterior
    "prior_sd": 0.10,            # skeptical prior on any edge: N(0, 0.1^2) R per episode
    # ---- weighting: equal live, shrinkage in shadow
    "weighting": "equal",        # "equal" or "shrinkage" (only switch after shadow beats equal out of sample)
    "shadow_k": 150,             # shrinkage strength (episodes)
    "weight_min": 0.5,
    "weight_max": 1.5,
    # ---- benching (very conservative; votes of a benched AI are ignored, it keeps being graded)
    "bench_min_episodes": 100,
    "bench_edge": -0.05,         # benched if P(edge < bench_edge) >= bench_prob
    "bench_prob": 0.95,
    # ---- strategies
    "max_strategies": 14,        # active + probation
    "max_probation": 3,          # probation slots (the library is a multiple-testing engine)
    "promote_min_episodes": 30,
    "promote_prob": 0.90,        # P(edge > 0) needed to promote, plus Benjamini-Hochberg over all ever tried
    "fdr_q": 0.10,
    "retire_prob": 0.90,         # probation retired when P(edge < 0) >= this
    "cusum_h": 30.0,             # active strategy retired when the down-CUSUM of episode R exceeds this
    "cusum_k": 0.0,
    # ---- sizing
    "max_risk_mult": 1.0,        # capped at HARD_MAX_RISK_MULT in code
    "min_risk_mult": 0.5,
    # ---- drought mode (unproven; off by default)
    "drought_decisions": 0,      # 0 = off
    "drought_lead_conf": 65,
    "drought_risk_mult": 0.5,
    "lean_prob_gap": 0.15,       # a HOLD "leans" a side when P_UP - P_DOWN exceeds this
    # ---- baselines
    "baselines": True,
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
    """Virtual trade on bid bars. BUY exits on bid, SELL exits on ask (= bid + spread).
    Returns (outcome, R) or None if there is not enough data yet."""
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    for i, b in enumerate(bars):
        if direction == "BUY":
            hit_sl, hit_tp = b.low <= sl, b.high >= tp
        else:
            hit_sl, hit_tp = b.high + spread >= sl, b.low + spread <= tp
        if hit_sl:                      # both in one bar -> assume the stop (conservative)
            return "SL", -1.0
        if hit_tp:
            return "TP", abs(tp - entry) / risk
        if i + 1 >= horizon:
            exit_ = b.close if direction == "BUY" else b.close + spread
            r = (exit_ - entry) / risk * (1 if direction == "BUY" else -1)
            return "TIME", r
    return None


def first_touch(ref: float, dist: float, bars: list[Bar], horizon: int):
    """Which of ref+dist / ref-dist does the bid touch first within the horizon?
    'up' | 'down' | 'neither' | 'ambiguous' (both in one bar) | None (window still open)."""
    if dist <= 0:
        dist = abs(ref) * 0.001 or 0.0001
    for i, b in enumerate(bars):
        up, dn = b.high >= ref + dist, b.low <= ref - dist
        if up and dn:
            return "ambiguous"
        if up:
            return "up"
        if dn:
            return "down"
        if i + 1 >= horizon:
            return "neither"
    return None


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
    """Multi-class Brier score relative to the uniform forecast: 2/3 - sum (p_i - o_i)^2.
    Uniform 1/3 each scores 0, a perfect forecast +2/3, a confident miss down to -4/3."""
    if not probs or first not in ("up", "down", "neither"):
        return None
    return 2 / 3 - sum((probs.get(k, 0.0) - (1.0 if k == first else 0.0)) ** 2 for k in ("up", "down", "neither"))


BIAS_DEFAULT_P = {"BULLISH": 0.6, "BEARISH": 0.4, "NEUTRAL": 0.5}


def _new_ai() -> dict:
    return {"calls": 0, "holds": 0, "trades": [], "info": [], "bias": [], "preds": 0, "errors": 0,
            "models": {}, "last_model": "", "recent": []}


# --------------------------------------------------------------------------------------------
class Brain:
    def __init__(self, state_dir: Path, ai_names: list[str], cfg: dict | None = None):
        self.state_dir = Path(state_dir)
        self.cfg = {**DEFAULT_LEARNING, **(cfg or {})}
        self.ais = list(ai_names)
        self.ledger = Ledger(self.state_dir / "ledger.jsonl")
        self._cache = None
        if not any(e["t"] == "strategy" for e in self.ledger.entries):
            for name, desc in SEED_STRATEGIES.items():
                self.ledger.append("strategy", name=name, action="add", status="active", desc=desc, by="seed")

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
            return 0.0                               # HOLD = 0: abstaining is neither rewarded nor punished
        return self.net_r(p, float(g.get("r", 0.0))) - self.cfg["tau_r"]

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
            elif t == "prediction":
                p = dict(e)
                preds[e["id"]] = p
                a = ai.setdefault(p["ai"], _new_ai())
                a["preds"] += 1
                if p.get("model"):
                    a["models"][p["model"]] = a["models"].get(p["model"], 0) + 1
                    a["last_model"] = p["model"]
                if p["decision"] == "ERROR":
                    a["errors"] += 1
            elif t == "grade":
                p = preds.get(e["id"])
                if not p:
                    continue
                p["graded"] = e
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
            elif t == "watchlist":
                watchlist = e["symbols"]
            elif t == "research":
                last_research = e["date"]

        # ---- episodes: merge overlapping same-direction calls on correlated instruments
        def span(p):
            st = int(p.get("server_time", 0))
            return st, st + c["horizon_bars"] * int(p.get("bar_seconds", 900))

        per_ai, per_model, per_sym, per_strat, per_combo = [], [], [], [], []
        for p, g, score in trades:
            st, en = span(p)
            ck = cluster_key(p["symbol"], p["decision"])
            per_ai.append(((p["ai"], ck), st, en, score))
            per_model.append(((p["ai"], p.get("model") or "?", ck), st, en, score))
            per_sym.append(((p["ai"], p["symbol"], p["decision"]), st, en, score))
            if p["ai"].startswith("_"):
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

        self._cache = {
            "ai": ai, "strategies": strategies, "combos": combos, "symbols": symbols, "by_model": by_model,
            "pending": {k: v for k, v in preds.items() if "graded" not in v and v["decision"] != "ERROR"},
            "pending_bias": {k: v for k, v in biases.items() if "graded" not in v},
            "watchlist": watchlist, "last_research": last_research, "decisions": decisions,
            "ever_tried": len(ever_tried),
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
                "info": round(sum(a["info"]) / len(a["info"]), 3) if a["info"] else 0.0, "info_n": len(a["info"]),
                "bias": round(sum(a["bias"]) / len(a["bias"]), 3) if a["bias"] else 0.0, "bias_n": len(a["bias"]),
                "errors": a["errors"], "error_rate": round(a["errors"] / a["preds"], 3) if a["preds"] else 0.0,
                "hold_rate": round(sum(d == "HOLD" for d in recent) / len(recent), 3) if recent else 0.0,
                "shadow_weight": round(shadow, 3),
                "weight": 1.0 if c["weighting"] == "equal" else round(shadow, 3),
                "benched": ep["n"] >= c["bench_min_episodes"] and prob_below(ep, c["bench_edge"]) >= c["bench_prob"],
                "model": a["last_model"],
            }
        # never bench so many that fewer than 2 AIs can vote
        active = [n for n in out if not out[n]["benched"]]
        for n in sorted(out, key=lambda k: out[k]["net_r"], reverse=True):
            if len(active) >= 2:
                break
            if out[n]["benched"]:
                out[n]["benched"] = False
                active.append(n)
        return out

    def baseline_table(self) -> dict[str, dict]:
        """The ensemble vs null baselines, all graded identically, counted in episodes."""
        st = self.stats()["ai"]
        out = {}
        for name in (ENSEMBLE,) + BASELINES:
            ep = self._summ(st.get(name, _new_ai())["trades"])
            out[name] = {"episodes": ep["n"], "net_r": round(ep["mean"], 3), "total": round(ep["mean"] * ep["n"], 2),
                         "t": round(ep["t"], 2), "p_edge": round(ep["p_pos"], 3)}
        out["_flat"] = {"episodes": 0, "net_r": 0.0, "total": 0.0, "t": 0.0, "p_edge": 0.5}
        return out

    def model_table(self) -> dict[str, dict]:
        """Episode results keyed by the model that actually answered (CLIs switch models silently)."""
        out = {}
        for (name, model), vals in self.stats()["by_model"].items():
            if name.startswith("_"):
                continue
            ep = self._summ(vals)
            out[f"{name}/{model}"] = {"episodes": ep["n"], "net_r": round(ep["mean"], 3), "t": round(ep["t"], 2)}
        return out

    def drought(self) -> int:
        """Consecutive decisions (all symbols) without a trade."""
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
            for x in smp:                       # one-sided down-CUSUM on episode R
                cus = max(0.0, cus - (x - c["cusum_k"]))
            out[name] = {"status": s.get("status", "probation"), "desc": s["desc"], "n": sm["n"],
                         "avg_r": round(sm["mean"], 3), "t": round(sm["t"], 2), "p_pos": round(sm["p_pos"], 3),
                         "post_r": round(sm["post_mean"], 4), "cusum": round(cus, 2),
                         "recent_r": round(sum(smp[-20:]) / len(smp[-20:]), 3) if smp else 0.0}
        return out

    # ---------------------------------------------------------------- record calls
    def record_calls(self, req: dict, answers: dict[str, dict], market_dir: Path | None = None):
        """answers: {ai: {"decision","confidence","sl","tp","strategies","probs","model",...}}
        Stored BEFORE any outcome is known. Baselines are recorded for the same request."""
        bid, ask = float(req.get("bid", 0)), float(req.get("ask", 0))
        atr = float(req.get("atr", 0))
        known = self.strategy_table()
        common = dict(req=req["id"], symbol=req["symbol"], market_key=req.get("market_key", file_key(req["symbol"])),
                      server_time=int(req.get("server_time", 0)), bar_seconds=int(req.get("bar_seconds", 900)))
        for name, a in answers.items():
            dec = a["decision"]
            pid = f"{req['id']}:{name}"
            extra = {k: a[k] for k in ("model", "answer_sha", "urls") if a.get(k)}
            if dec == "ERROR":
                self._append("prediction", id=pid, ai=name, decision="ERROR",
                             error=str(a.get("error", ""))[:200], **common, **extra)
                continue
            self._record_one(pid, name, dec, a, bid, ask, atr, req, known, common, extra)
        if self.cfg["baselines"] and bid > 0 and ask > 0:
            self._record_baselines(req, bid, ask, atr, market_dir, common)

    def _record_one(self, pid, name, dec, a, bid, ask, atr, req, known, common, extra):
        entry = ask if dec == "BUY" else bid if dec == "SELL" else (bid + ask) / 2
        sl, tp = float(a.get("sl", 0.0) or 0.0), float(a.get("tp", 0.0) or 0.0)
        if dec in ("BUY", "SELL"):
            sl, tp = normalize_levels(dec, entry, sl, tp, atr, float(req.get("sl_atr", 1.5)),
                                      float(req.get("tp_atr", 3.0)))
        strats = [s for s in a.get("strategies", []) if known.get(s, {}).get("status") in ("active", "probation")]
        rec = dict(id=pid, ai=name, decision=dec, confidence=int(a.get("confidence", 0) or 0), entry=entry,
                   sl=sl, tp=tp, ref=bid, spread=max(ask - bid, 0.0), atr=atr, strategies=strats[:3],
                   sl_atr=float(req.get("sl_atr", 1.5)), tp_atr=float(req.get("tp_atr", 3.0)), **common, **extra)
        if a.get("probs"):
            rec["probs"] = a["probs"]
        self._append("prediction", **rec)

    def _record_baselines(self, req, bid, ask, atr, market_dir, common):
        rnd = "BUY" if int(hashlib.sha256(str(req["id"]).encode()).hexdigest(), 16) % 2 == 0 else "SELL"
        picks = {"_random": rnd}
        if market_dir is not None:
            d1 = read_bars(Path(market_dir) / f"{common['market_key']}_D1.csv")   # closed D1 bars only
            if len(d1) >= 20:
                sma = sum(b.close for b in d1[-20:]) / 20
                picks["_trend"] = "BUY" if d1[-1].close > sma else "SELL"
        for name, dec in picks.items():
            self._record_one(f"{req['id']}:{name}", name, dec, {}, bid, ask, atr, req, {}, common, {})

    # ---------------------------------------------------------------- grading (real prices only)
    def grade_pending(self, market_dir: Path) -> int:
        st, c = self.stats(), self.cfg
        cache: dict[str, list[Bar]] = {}
        graded = 0
        for pid, p in list(st["pending"].items()):
            if p["decision"] == "HOLD" and not p.get("probs"):
                self._append("grade", id=pid, outcome="HOLD", r=0.0, points=0.0, first=None)
                graded += 1
                continue
            key = p.get("market_key") or file_key(p["symbol"])
            if key not in cache:
                cache[key] = read_bars(Path(market_dir) / f"{key}_M15.csv")
            start = p["server_time"] - p["server_time"] % p.get("bar_seconds", 900)
            bars = [b for b in cache[key] if b.time >= start]
            first = None
            if p.get("probs"):
                first = first_touch(p.get("ref", p["entry"]), c["prob_k_atr"] * p["atr"], bars, c["horizon_bars"])
                if first is None:
                    continue
            if p["decision"] in ("BUY", "SELL"):
                res = simulate(p["decision"], p["entry"], p["sl"], p["tp"], bars, p["spread"], c["horizon_bars"])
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
        # Benjamini-Hochberg across every strategy ever tried (the library is a multiple-testing engine)
        cands = [(1 - phi(s["t"]), n) for n, s in table.items()
                 if s["status"] == "probation" and s["n"] >= c["promote_min_episodes"]]
        cands.sort()
        k = 0
        for i, (pv, _) in enumerate(cands, 1):
            if pv <= c["fdr_q"] * i / m:
                k = i
        fdr_pass = {n for _, n in cands[:k]}
        for name, s in table.items():
            if s["status"] == "probation" and s["n"] >= c["promote_min_episodes"]:
                if s["p_pos"] >= c["promote_prob"] and name in fdr_pass:
                    self._append("strategy", name=name, action="promote", status="active",
                                 reason=f"{s['n']} episodes avg {s['avg_r']:+.2f}R, P(edge>0)={s['p_pos']:.2f}")
                elif 1 - s["p_pos"] >= c["retire_prob"]:
                    self._append("strategy", name=name, action="retire", status="retired",
                                 reason=f"probation failed: {s['n']} episodes avg {s['avg_r']:+.2f}R")
            elif s["status"] == "active" and s["cusum"] > c["cusum_h"] and len(active) > 2:
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"CUSUM {s['cusum']:.1f} > {c['cusum_h']} ({s['n']} episodes)")
                active.remove(name)

    # ---------------------------------------------------------------- decision (equal weights by default)
    def decide(self, req: dict, answers: dict[str, dict], record: bool = True) -> dict:
        d = self._decide(req, answers)
        if record:
            self._append("decision", req=req.get("id", ""), symbol=req.get("symbol", ""), decision=d["decision"],
                         mode=d.get("mode", "normal"))
            if d["decision"] in ("BUY", "SELL") and float(req.get("bid", 0)) > 0:
                common = dict(req=req["id"], symbol=req["symbol"],
                              market_key=req.get("market_key", file_key(req["symbol"])),
                              server_time=int(req.get("server_time", 0)), bar_seconds=int(req.get("bar_seconds", 900)))
                self._record_one(f"{req['id']}:{ENSEMBLE}", ENSEMBLE, d["decision"],
                                 {"sl": d["sl"], "tp": d["tp"]}, float(req["bid"]), float(req["ask"]),
                                 float(req.get("atr", 0)), req, {}, common, {"mult": d["mult"]})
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
        """Optional fallback after a long no-trade streak (off by default - no evidence it helps)."""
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

    def _decide(self, req: dict, answers: dict[str, dict]) -> dict:
        c = self.cfg
        board = self.board()
        table = self.strategy_table()
        active = [a for a in answers if a in board and not board[a]["benched"] and answers[a]["decision"] != "ERROR"]
        if len(active) < 2:
            return {"decision": "NONE", "sl": 0, "tp": 0, "mult": 1.0, "reason": "fewer than 2 valid active AIs"}
        need = c["min_votes"] if len(active) >= 3 else 2
        side_n = {s: sum(answers[a]["decision"] == s for a in active) for s in ("BUY", "SELL")}
        side_w = {s: sum(board[a]["weight"] for a in active if answers[a]["decision"] == s) for s in ("BUY", "SELL")}
        side, mode = None, "normal"
        for s, o in (("BUY", "SELL"), ("SELL", "BUY")):
            if side_n[s] >= need and side_w[s] > side_w[o]:
                side = s
        dry = self.drought()
        if not side and c["drought_decisions"] and dry >= c["drought_decisions"]:
            dt_ = self._drought_trade(req, answers, board, active)
            if dt_:
                side, mode = dt_[0], "drought"
        if not side:
            return {"decision": "NONE", "sl": 0, "tp": 0, "mult": 1.0, "mode": "normal",
                    "reason": f"no majority (BUY {side_n['BUY']} SELL {side_n['SELL']} of {len(active)})"}
        agree = [a for a in active if answers[a]["decision"] == side]
        entry = float(req["ask"] if side == "BUY" else req["bid"])
        wsum = sum(board[a]["weight"] for a in agree)
        sl = tp = 0.0
        for a in agree:
            s_, t_ = normalize_levels(side, entry, answers[a].get("sl", 0), answers[a].get("tp", 0),
                                      float(req.get("atr", 0)), float(req.get("sl_atr", 1.5)),
                                      float(req.get("tp_atr", 3.0)))
            sl += s_ * board[a]["weight"] / wsum
            tp += t_ * board[a]["weight"] / wsum
        # size: fixed risk; the only adjustment is DOWN, for strategies whose posterior edge is negative
        used = {s for a in agree for s in answers[a].get("strategies", []) if table.get(s, {}).get("n", 0) >= 5}
        post = sum(table[s]["post_r"] for s in used) / len(used) if used else 0.0
        hi = min(c["max_risk_mult"], HARD_MAX_RISK_MULT)
        mult = clamp(1 + 3 * min(post, 0.0), c["min_risk_mult"], hi)     # posterior -0.1R/episode -> 0.7x
        if mode == "drought":
            mult = clamp(mult * c["drought_risk_mult"], 0.1, hi)
        digits = int(req.get("digits", 5))
        reason = f"{side} {len(agree)}/{len(active)} (equal weights)" if c["weighting"] == "equal" else \
            f"{side} {len(agree)}/{len(active)} weight {side_w[side]:.2f}"
        if mode == "drought":
            reason = f"DROUGHT MODE after {dry} no-trade decisions: {side} by " + ", ".join(agree) + " + lean support"
        if used:
            reason += " | strategies " + ", ".join(f"{s}({table[s]['avg_r']:+.2f}R n{table[s]['n']})" for s in sorted(used))
        return {"decision": side, "sl": round(sl, digits), "tp": round(tp, digits), "mult": round(mult, 2),
                "reason": reason, "mode": mode}

    # ---------------------------------------------------------------- texts for humans (NOT for AI prompts)
    def scoreboard_text(self) -> str:
        lines = []
        for name, b in sorted(self.board().items(), key=lambda kv: kv[1]["net_r"], reverse=True):
            lines.append(f"  {name:8s} {b['episodes']:4d} episodes  net {b['net_r']:+.3f}R/ep (t {b['t']:+.2f}, "
                         f"P(edge>0) {b['p_edge']:.2f}) | prob {b['info']:+.3f} (n{b['info_n']}) | "
                         f"bias {b['bias']:+.3f} (n{b['bias_n']}) | HOLD {b['hold_rate'] * 100:.0f}% | "
                         f"errors {b['error_rate'] * 100:.0f}% | w {b['weight']:.2f} (shadow {b['shadow_weight']:.2f})"
                         f"{' | BENCHED' if b['benched'] else ''} | {b['model'] or '?'}")
        return "\n".join(lines)

    def baselines_text(self) -> str:
        return "\n".join(f"  {n:10s} {b['episodes']:4d} episodes  net {b['net_r']:+.3f}R/ep  total {b['total']:+.2f}R "
                         f"(t {b['t']:+.2f})" for n, b in self.baseline_table().items())

    def strategies_text(self, with_stats: bool = True) -> str:
        t = self.strategy_table()
        out = []
        for status in ("active", "probation"):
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
                            key=lambda kv: sum(kv[1]) / len(kv[1]), reverse=True)[:5]
            if combos:
                out.append("  Stacked combos: " + "; ".join(
                    f"{k} ({len(v)} ep, avg {sum(v) / len(v):+.2f}R)" for k, v in combos))
        return "\n".join(out)

    def own_record_text(self, ai: str) -> str:
        """An AI's OWN aggregate record (no rivals, no formula) - used only in the daily research prompt."""
        b = self.board().get(ai)
        if not b or not b["calls"]:
            return "  (no graded calls yet)"
        s = (f"  {b['calls']} graded calls, {b['episodes']} independent trade episodes, average {b['net_r']:+.2f}R "
             f"per episode after costs (t {b['t']:+.2f}). With fewer than ~100 episodes this is mostly noise.\n")
        per = [(sym, v[ai]) for sym, v in self.stats()["symbols"].items() if ai in v]
        if per:
            s += "  by symbol: " + " | ".join(f"{sym} {len(r)} ep avg {sum(r) / len(r):+.2f}R" for sym, r in per)
        return s

    # ---------------------------------------------------------------- prompt context (kept independent)
    def learning_context(self, ai: str, symbol: str, lessons: str = "") -> str:
        """No scoreboard, no rivals, no shared brief, no scoring formula, no drought pressure (P1):
        three independent voters must not be anchored on each other or on recent luck."""
        s = "=== CONTEXT ===\n"
        s += "STRATEGY LIBRARY (cite 1-3 names on the STRATEGIES line when you BUY/SELL):\n"
        s += self.strategies_text(with_stats=False) + "\n"
        if lessons:
            s += "YOUR OWN NOTES FROM YOUR DAILY REVIEW (unverified, written by you):\n" + lessons[:900] + "\n"
        return s + "=== END CONTEXT ===\n\n"

    def output_extra(self, req: dict | None = None) -> str:
        req = req or {}
        c = self.cfg
        try:
            dg = int(req.get("digits", 5))
            dist = round(c["prob_k_atr"] * float(req.get("atr", 0)), dg)
            bid = round(float(req.get("bid", 0)), dg)
            what = f"{dist} ({c['prob_k_atr']} x ATR(M15)) from the current bid {bid}"
        except (TypeError, ValueError):
            what = f"{c['prob_k_atr']} x ATR(M15) from the current bid"
        h = c["horizon_bars"]
        return ("\nADDITIONAL REQUIRED LINES (put them right after TAKE_PROFIT, also when you HOLD):\n"
                f"P_UP: 0-100 = probability the bid first RISES by {what} before falling by the same distance, "
                f"within the next {h} M15 bars\n"
                f"P_DOWN: 0-100 = probability the bid first FALLS by that distance before rising by it, within "
                f"{h} M15 bars\n"
                "P_NEITHER: 0-100 = probability neither level is reached in that time  "
                "(P_UP + P_DOWN + P_NEITHER = 100)\n"
                "STRATEGIES: 1-3 names from the strategy library this call is based on, comma separated "
                "(NONE for HOLD)\n"
                "SOURCES: the URLs you used, comma separated (or NONE)\n"
                "Your probabilities are graded with a proper scoring rule: your best score comes from reporting "
                "exactly what you believe. HOLD is a fine answer when there is no edge.\n")

    # ---------------------------------------------------------------- daily research
    def record_biases(self, date: str, ai: str, biases: dict[str, str], market_dir: Path,
                      p_up: dict[str, float] | None = None):
        p_up = p_up or {}
        for sym, bias in biases.items():
            key = file_key(sym)
            m15 = read_bars(Path(market_dir) / f"{key}_M15.csv", drop_forming=False)
            d1 = read_bars(Path(market_dir) / f"{key}_D1.csv", drop_forming=False)
            if not m15 or len(d1) < 16:
                continue
            extra = {"p_up": p_up[sym]} if sym in p_up else {}
            self._append("bias", id=f"{date}:{ai}:{sym}", ai=ai, symbol=sym, market_key=key, bias=bias,
                         entry=m15[-1].close, d1_bar_time=d1[-1].time, d1_atr=atr_from_bars(d1[:-1]), **extra)

    def apply_research(self, date: str, results: dict[str, dict], available: list[str], current: list[str],
                       max_symbols: int, votes_needed: int) -> dict:
        """results: {ai: parsed research}. Watchlist & strategy changes need votes; returns a change log."""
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

        log = {"added": [], "removed": [], "strategies": []}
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
            if table.get(name, {}).get("status") in ("active", "probation") and len(who) >= votes_needed \
                    and (table[name]["status"] == "probation" or active_n > 2):
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"research vote ({', '.join(sorted(who))})")
                active_n -= table[name]["status"] == "active"
                log["strategies"].append(f"retired {name}")
        table = self.strategy_table()
        live = sum(1 for s in table.values() if s["status"] in ("active", "probation"))
        prob = sum(1 for s in table.values() if s["status"] == "probation")
        for a, r in voters.items():
            ns = r.get("new_strategy")
            if not ns or live >= self.cfg["max_strategies"] or prob >= self.cfg["max_probation"]:
                continue
            name, desc = strat_name(ns[0]), ns[1].strip()[:400]
            if len(name) < 3 or not desc:
                continue
            cur = table.get(name)
            if cur and cur["status"] in ("active", "probation"):
                continue
            self._append("strategy", name=name, action="revive" if cur else "add", status="probation",
                         desc=desc, by=a)
            table[name] = {"status": "probation"}
            live += 1
            prob += 1
            log["strategies"].append(f"{'revived' if cur else 'new'} {name} (by {a}, probation)")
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
           "retire": [], "lessons": []}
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
    rt = _field(text, "STRATEGY_RETIRE")
    if rt and not rt.upper().startswith("NONE"):
        out["retire"] = [strat_name(x) for x in re.split(r"[,;]", rt) if strat_name(x)]
    m = re.search(r"LESSONS\s*[:\-]\s*(.*)$", text, re.I | re.S)
    if m:
        for ln in m.group(1).splitlines():
            if not ln.strip():
                if out["lessons"]:
                    break          # blank line ends the list (e.g. before "Sources:")
                continue
            if re.match(r"\s*(sources?|references?)\s*:", ln, re.I):
                break
            out["lessons"].append(ln.strip(" -*\t•"))
            if len(out["lessons"]) == 5:
                break
    return out
