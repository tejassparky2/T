"""
Learning engine for the AI TriVote bridge (v3 - evidence-based scoring).

Everything is computed by the bridge from REAL PRICE DATA exported by the EA. The AIs only send
text; nothing they write can change a score. Design follows the research report
(reports/Improving AI TriVote trading system.md):

  * Trades are scored on NET R (spread + commission) minus a small hurdle; HOLD scores 0.
    No confidence multiplier (it was an improper score that rewarded overstating confidence).
  * Every call also carries a 3-way probability forecast (up-first / down-first / neither) graded
    with a strictly proper Brier score in a SEPARATE information stream. Daily bias calls are
    probabilities graded with a proper Brier-type score in their own stream.
  * Errors (CLI timeout / quota) are abstentions, tracked as reliability - not as bad forecasts.
  * Overlapping same-direction calls are merged into EPISODES (one independent observation);
    strategies are credited once per symbol-episode, not once per AI.
  * Votes are EQUAL weight. Points-based weights are computed in SHADOW only (k=100 shrinkage).
  * Benching, promotion and retirement use posterior probabilities under a skeptical prior,
    minimum sample sizes and CUSUM drift detection - not short rolling windows.
  * The lot multiplier can only REDUCE size (cap 1.0 by default).
  * Null baselines (random direction, D1 trend rule) are graded identically, and a within-call
    randomisation test reports whether an AI's direction choice beats chance.
  * Grading starts at the time the answer arrived, on M1 bars when available, over the same
    horizon the EA uses for its time exit.

The hash-chained ledger (state/ledger.jsonl) is the single source of truth; every statistic is
re-derived by replaying it, and a modified ledger stops the bridge.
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
from urllib.parse import urlparse

# --------------------------------------------------------------------------------------------
# Strategy library. Status reflects the evidence review: unsupported ideas start on probation,
# news_momentum is retired (price discovery after scheduled news finishes in minutes).
SEED_STRATEGIES = {
    "trend_pullback": ("active", "Trade in the D1/H4 trend direction after a pullback to H1 support/resistance or the "
                                 "20/50 SMA; enter on an M15 rejection candle."),
    "breakout_retest": ("active", "Break of a clear H1/H4 range or round-number level; enter on the retest of the "
                                  "broken level (stops cluster beyond round numbers)."),
    "fundamental_bias": ("active", "Trade the dominant macro driver (rates, central-bank tone, risk sentiment, data "
                                   "surprises) only when the chart confirms it."),
    "range_reversion": ("probation", "In a sideways H4 market, fade the range edges at strong support/resistance after "
                                     "a reversal candle."),
    "momentum_divergence": ("probation", "Momentum divergence (e.g. RSI vs price on H1) at an extreme / key level; "
                                         "trade the reversal."),
    "session_breakout": ("probation", "London / New York open breakout of the Asian-session range in the direction "
                                      "of the higher-timeframe bias."),
    "liquidity_sweep": ("probation", "Price sweeps a prior high/low and closes back inside; trade the reversal "
                                     "(ICT/SMC style - no published evidence)."),
    "news_momentum": ("retired", "After a high-impact release, trade continuation of the first move (retired: the "
                                 "move completes within minutes, faster than this system can act)."),
}

DEFAULT_LEARNING = {
    "horizon_minutes": 240,      # fallback; normally taken from the EA (max_hold_minutes)
    "min_votes": 2,
    "hurdle_r": 0.03,            # a trade must beat HOLD (0) by this much
    "prob_k_atr": 1.0,           # 3-way forecast: +/- k x ATR(M15) first-touch within the horizon
    "prior_sd": 0.10,            # skeptical prior on the per-episode edge (R)
    "sd_floor": 0.5,             # minimum sd(R) used in posteriors
    "shadow_shrink_k": 100,      # shadow weights: 1 + sum(R)/(n + k)
    "bench_min_n": 100,          # episodes before an AI can be benched
    "bench_edge": -0.05,
    "bench_prob": 0.95,          # bench if P(edge < bench_edge) >= this
    "promote_min_n": 30,         # episodes before a probation strategy can be promoted / retired
    "promote_prob": 0.90,
    "retire_prob": 0.90,
    "cusum_h_sd": 25,            # retire an active strategy when CUSUM of losses exceeds 25 x sd(R)
    "max_probation": 3,
    "max_strategies": 14,
    "max_risk_mult": 1.0,        # downward-only by default
    "bias_points": 0.30,
    "web_penalty_mult": 0.5,     # size multiplier when a vote relies on non-allowlisted sources
    "news_flip_mult": 0.75,      # size multiplier when all agreeing AIs flip from no-trade citing web sources
    "perm_draws": 2000,
}

DEFAULT_ALLOWLIST = [
    "federalreserve.gov", "ecb.europa.eu", "bankofengland.co.uk", "boj.or.jp", "snb.ch", "rba.gov.au",
    "bankofcanada.ca", "rbnz.govt.nz", "bls.gov", "bea.gov", "treasury.gov", "census.gov", "ons.gov.uk",
    "ec.europa.eu", "destatis.de", "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "wsj.com",
    "cnbc.com", "marketwatch.com", "forexfactory.com", "investing.com", "fxstreet.com", "dailyfx.com",
    "kitco.com", "lbma.org.uk", "cmegroup.com", "gold.org", "tradingeconomics.com",
]

STRAT_NAME_RE = re.compile(r"[^a-z0-9_]+")
BASELINES = ("~random", "~trend")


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


def domain_of(s: str) -> str:
    s = s.strip().strip("<>()[]\"'.,;").lower()
    if not s:
        return ""
    if "://" not in s:
        s = "http://" + s
    host = urlparse(s).hostname or ""
    return host[4:] if host.startswith("www.") else host


def allowed_domain(d: str, allowlist: list[str]) -> bool:
    return any(d == a or d.endswith("." + a) for a in allowlist)


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def posterior(samples: list[float], prior_sd: float, sd_floor: float = 0.5) -> tuple[float, float, int]:
    """Normal-normal posterior of the mean edge with a zero-centred skeptical prior."""
    n = len(samples)
    if n == 0:
        return 0.0, prior_sd, 0
    m = sum(samples) / n
    s = math.sqrt(sum((x - m) ** 2 for x in samples) / (n - 1)) if n > 1 else 1.2
    s = max(s, sd_floor)
    var = 1 / (1 / prior_sd ** 2 + n / s ** 2)
    return var * (n * m / s ** 2), math.sqrt(var), n


def prob_above(mu: float, sd: float, x: float = 0.0) -> float:
    return 1 - norm_cdf((x - mu) / sd) if sd > 0 else float(mu > x)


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
            return "TIME", (exit_ - entry) / risk * (1 if direction == "BUY" else -1)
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


def first_touch(mid: float, k: float, bars: list[Bar], horizon: int):
    """3-way outcome: 'UP' if +k is touched before -k, 'DOWN' the reverse, 'NEITHER' otherwise
    (also when one bar touches both). None while the window is still open."""
    for i, b in enumerate(bars):
        up, dn = b.high >= mid + k, b.low <= mid - k
        if up and dn:
            return "NEITHER"
        if up:
            return "UP"
        if dn:
            return "DOWN"
        if i + 1 >= horizon:
            return "NEITHER"
    return None


def brier_skill(probs: dict, outcome: str) -> float:
    """Uniform forecast scores 0; perfect forecast +0.667; confidently wrong down to -1.333."""
    bs = sum((probs.get(c, 0.0) - (1.0 if c == outcome else 0.0)) ** 2 for c in ("UP", "DOWN", "NEITHER"))
    return round(2 / 3 - bs, 4)


# --------------------------------------------------------------------------------------------
class Brain:
    def __init__(self, state_dir: Path, ai_names: list[str], cfg: dict | None = None,
                 allowlist: list[str] | None = None):
        self.state_dir = Path(state_dir)
        self.cfg = {**DEFAULT_LEARNING, **(cfg or {})}
        self.ais = list(ai_names)
        self.allowlist = [a.lower() for a in (allowlist if allowlist is not None else DEFAULT_ALLOWLIST)]
        self.ledger = Ledger(self.state_dir / "ledger.jsonl")
        self._cache = None
        if not any(e["t"] == "strategy" for e in self.ledger.entries):
            for name, (status, desc) in SEED_STRATEGIES.items():
                self._append("strategy", name=name, action="add", status=status, desc=desc, by="seed")
        if not any(e["t"] == "migration" and e.get("name") == "evidence_v3" for e in self.ledger.entries):
            table = self.strategy_table()
            for name, (status, _) in SEED_STRATEGIES.items():
                if table.get(name, {}).get("status") == "active" and status != "active":
                    self._append("strategy", name=name, action="demote" if status == "probation" else "retire",
                                 status=status, reason="research review: no supporting evidence")
            self._append("migration", name="evidence_v3")

    def _append(self, kind, **data):
        self._cache = None
        return self.ledger.append(kind, **data)

    # ---------------------------------------------------------------- replay (single source of truth)
    def stats(self) -> dict:
        if self._cache is not None:
            return self._cache
        def new_ai():
            return {"episodes": {}, "ep_order": [], "alt": {}, "calls": [], "n_calls": 0, "n_hold": 0,
                    "n_err": 0, "info": [], "bias": [], "models": {}}
        ai: dict[str, dict] = {}
        strategies: dict[str, dict] = {}
        preds: dict[str, dict] = {}
        biases: dict[str, dict] = {}
        decisions: dict[str, str] = {}
        fills: dict[str, dict] = {}
        watchlist, last_research, tried = None, "", 0

        for e in self.ledger.entries:
            t = e["t"]
            if t == "strategy":
                s = strategies.setdefault(e["name"], {"eps": {}, "ep_order": [], "since": e["ts"], "desc": "", "by": ""})
                if e["action"] in ("add", "revive"):
                    s.update(status=e.get("status", "probation"), desc=e.get("desc", s["desc"]), by=e.get("by", ""),
                             since=e["ts"], eps={}, ep_order=[])
                    if e.get("by") != "seed":
                        tried += 1
                else:
                    s["status"] = e.get("status", s.get("status"))
            elif t == "prediction":
                preds[e["id"]] = dict(e)
                a = ai.setdefault(e["ai"], new_ai())
                a["n_calls"] += 1
                if e.get("model"):
                    a["models"][e["model"]] = a["models"].get(e["model"], 0) + 1
            elif t == "grade":
                p = preds.get(e["id"])
                if not p:
                    continue
                p["graded"] = e
                a = ai.setdefault(p["ai"], new_ai())
                a["calls"].append((p, e))
                if e["outcome"] == "ERROR":
                    a["n_err"] += 1
                    continue
                if e.get("info") is not None:
                    a["info"].append(e["info"])
                if p["decision"] == "HOLD":
                    a["n_hold"] += 1
                    continue
                ep = p.get("episode", p["id"])
                if ep not in a["episodes"]:
                    a["episodes"][ep] = []
                    a["alt"][ep] = []
                    a["ep_order"].append(ep)
                a["episodes"][ep].append(e["points"])
                a["alt"][ep].append(e.get("points_alt", -e["points"]))
                sep = p.get("sym_episode", ep)
                for sname in p.get("strategies", []):
                    s = strategies.get(sname)
                    if s and e["ts"] >= s["since"]:
                        if sep not in s["eps"]:
                            s["eps"][sep] = []
                            s["ep_order"].append(sep)
                        s["eps"][sep].append(e["r"])
            elif t == "bias":
                biases[e["id"]] = dict(e)
            elif t == "bias_grade":
                b = biases.get(e["id"])
                if b:
                    b["graded"] = e
                    ai.setdefault(b["ai"], new_ai())["bias"].append(e["points"])
            elif t == "decision":
                decisions[e.get("symbol", "")] = e["decision"]
            elif t == "fill":
                fills[e["req"]] = e
            elif t == "watchlist":
                watchlist = e["symbols"]
            elif t == "research":
                last_research = e["date"]

        self._cache = {
            "ai": ai, "strategies": strategies, "preds": preds,
            "pending": {k: v for k, v in preds.items() if "graded" not in v},
            "pending_bias": {k: v for k, v in biases.items() if "graded" not in v},
            "decisions": decisions, "fills": fills, "watchlist": watchlist,
            "last_research": last_research, "tried": tried,
        }
        return self._cache

    # ---------------------------------------------------------------- scoreboard (measurement only)
    def _ai_row(self, a: dict) -> dict:
        c = self.cfg
        eps = [sum(a["episodes"][k]) / len(a["episodes"][k]) for k in a["ep_order"]]
        alts = [sum(a["alt"][k]) / len(a["alt"][k]) for k in a["ep_order"]]
        mu, sd, n = posterior(eps, c["prior_sd"], c["sd_floor"])
        non_err = a["n_calls"] - a["n_err"]
        return {
            "episodes": n, "net_r": round(sum(eps), 2), "mean_r": round(sum(eps) / n, 3) if n else 0.0,
            "p_edge": round(prob_above(mu, sd), 3), "post_mu": round(mu, 3),
            "p_value": self.perm_pvalue(eps, alts),
            "shadow_weight": round(clamp(1 + sum(eps) / (n + c["shadow_shrink_k"]), 0.25, 2.0), 3),
            "info": round(sum(a["info"]) / len(a["info"]), 3) if a["info"] else None, "n_info": len(a["info"]),
            "bias": round(sum(a["bias"]), 2), "n_bias": len(a["bias"]),
            "hold_rate": round(a["n_hold"] / non_err, 3) if non_err else 0.0,
            "error_rate": round(a["n_err"] / a["n_calls"], 3) if a["n_calls"] else 0.0,
            "calls": a["n_calls"], "models": dict(a["models"]),
            "benched": n >= c["bench_min_n"] and prob_above(mu, sd, c["bench_edge"]) <= 1 - c["bench_prob"],
        }

    def perm_pvalue(self, eps: list[float], alts: list[float]) -> float | None:
        """Within-call randomisation: under 'no directional skill' each episode is equally likely to
        have been the chosen side or its mirror. p = share of random draws at least as good."""
        n = len(eps)
        if n < 10:
            return None
        obs = sum(eps)
        rng = random.Random(1234 + n)
        hits = 0
        for _ in range(self.cfg["perm_draws"]):
            if sum(x if rng.random() < 0.5 else y for x, y in zip(eps, alts)) >= obs:
                hits += 1
        return round((hits + 1) / (self.cfg["perm_draws"] + 1), 4)

    def board(self, include_baselines: bool = False) -> dict[str, dict]:
        st = self.stats()
        names = list(self.ais) + (list(BASELINES) if include_baselines else [])
        empty = {"episodes": {}, "ep_order": [], "alt": {}, "calls": [], "n_calls": 0, "n_hold": 0, "n_err": 0,
                 "info": [], "bias": [], "models": {}}
        out = {n: self._ai_row(st["ai"].get(n, empty)) for n in names}
        active = [n for n in self.ais if not out[n]["benched"]]
        for n in sorted(self.ais, key=lambda k: out[k]["post_mu"], reverse=True):   # always >= 2 voters
            if len(active) >= 2:
                break
            if out[n]["benched"]:
                out[n]["benched"] = False
                active.append(n)
        return out

    def strategy_table(self) -> dict[str, dict]:
        c, out = self.cfg, {}
        for name, s in self.stats()["strategies"].items():
            eps = [sum(s["eps"][k]) / len(s["eps"][k]) for k in s["ep_order"]]
            mu, sd, n = posterior(eps, c["prior_sd"], c["sd_floor"])
            sdr = max(math.sqrt(sum((x - sum(eps) / n) ** 2 for x in eps) / (n - 1)) if n > 1 else 1.2, c["sd_floor"])
            cus = 0.0
            for x in eps:                                   # CUSUM of losses (k = 0)
                cus = max(0.0, cus - x)
            out[name] = {"status": s.get("status", "probation"), "desc": s["desc"], "n": n,
                         "mean_r": round(sum(eps) / n, 3) if n else 0.0, "p_edge": round(prob_above(mu, sd), 3),
                         "cusum": round(cus, 2), "cusum_h": round(c["cusum_h_sd"] * sdr, 1), "by": s.get("by", "")}
        return out

    # ---------------------------------------------------------------- record calls
    def last_decision(self, symbol: str) -> str:
        return self.stats()["decisions"].get(symbol, "NONE")

    def _episode(self, ai: str, symbol: str, side: str, t: int, horizon_s: int, any_ai: bool = False) -> str | None:
        """Reuse an open episode: same symbol + direction (+ same AI unless any_ai) within the horizon."""
        for p in reversed(list(self.stats()["preds"].values())):
            if p.get("symbol") != symbol or p.get("decision") != side or p["ai"] in BASELINES:
                continue
            if not any_ai and p["ai"] != ai:
                continue
            if t - p.get("answer_time", p.get("server_time", 0)) < horizon_s:
                return p.get("sym_episode" if any_ai else "episode")
            return None
        return None

    def record_calls(self, req: dict, answers: dict[str, dict], answer_time: int | None = None,
                     trend_side: str | None = None):
        """answers: {ai: {"decision","confidence","sl","tp","strategies","probs","sources","model"}}.
        Stored BEFORE any outcome is known."""
        bid, ask = float(req.get("bid", 0)), float(req.get("ask", 0))
        atr = float(req.get("atr", 0))
        server_t = int(req.get("server_time", 0))
        t = int(answer_time if answer_time is not None else server_t)
        horizon = int(req.get("max_hold_minutes", self.cfg["horizon_minutes"]))
        known = self.strategy_table()
        common = dict(req=req["id"], symbol=req["symbol"], market_key=req.get("market_key", file_key(req["symbol"])),
                      spread=max(ask - bid, 0.0), atr=atr, server_time=server_t, answer_time=t, horizon_min=horizon,
                      comm_price=float(req.get("comm_price", 0) or 0), mid=(bid + ask) / 2,
                      sl_atr=float(req.get("sl_atr", 1.5)), tp_atr=float(req.get("tp_atr", 3.0)))
        for name, a in answers.items():
            dec = a["decision"]
            pid = f"{req['id']}:{name}"
            if dec == "ERROR":
                self._append("prediction", id=pid, ai=name, decision="ERROR", model=a.get("model", ""), **common)
                self._append("grade", id=pid, outcome="ERROR", r=0.0, points=0.0)   # abstention, not a forecast
                continue
            entry = ask if dec == "BUY" else bid if dec == "SELL" else (bid + ask) / 2
            sl, tp = a.get("sl", 0.0), a.get("tp", 0.0)
            extra = {}
            if dec in ("BUY", "SELL"):
                sl, tp = normalize_levels(dec, entry, sl, tp, atr, common["sl_atr"], common["tp_atr"])
                extra["episode"] = self._episode(name, req["symbol"], dec, t, horizon * 60) or pid
                extra["sym_episode"] = self._episode(name, req["symbol"], dec, t, horizon * 60, any_ai=True) or pid
            strats = [s for s in a.get("strategies", []) if known.get(s, {}).get("status") in ("active", "probation")]
            self._append("prediction", id=pid, ai=name, decision=dec, confidence=int(a.get("confidence", 0)),
                         entry=entry, sl=sl, tp=tp, strategies=strats[:3], probs=a.get("probs"),
                         sources=a.get("sources", [])[:10], model=a.get("model", ""), **extra, **common)
        # null baselines, graded identically (they never vote); one episode per request
        sides = {"~random": "BUY" if int(hashlib.sha256(req["id"].encode()).hexdigest(), 16) % 2 else "SELL"}
        if trend_side in ("BUY", "SELL"):
            sides["~trend"] = trend_side
        for name, side in sides.items():
            pid = f"{req['id']}:{name}"
            entry = ask if side == "BUY" else bid
            sl, tp = normalize_levels(side, entry, 0, 0, atr, common["sl_atr"], common["tp_atr"])
            self._append("prediction", id=pid, ai=name, decision=side, confidence=50, entry=entry, sl=sl, tp=tp,
                         strategies=[], probs=None, sources=[], model="rule", episode=pid, sym_episode=pid, **common)

    def record_fill(self, req_id: str, fill: dict):
        self._append("fill", req=req_id, **{k: fill[k] for k in fill if k in
                                             ("status", "price", "server_time", "lots", "risk_pct", "reason", "ticket")})

    # ---------------------------------------------------------------- grading (real prices only)
    def _window(self, p: dict, market_dir: Path, cache: dict):
        """Bars after the answer: M1 if the file covers the start, else M15. Returns (bars, horizon_bars)."""
        key = p.get("market_key") or file_key(p["symbol"])
        start = p.get("answer_time", p.get("server_time", 0))
        horizon_min = p.get("horizon_min", self.cfg["horizon_minutes"])
        for tf, sec in (("M1", 60), ("M15", 900)):
            if (key, tf) not in cache:
                cache[(key, tf)] = read_bars(Path(market_dir) / f"{key}_{tf}.csv")
            bars = cache[(key, tf)]
            if not bars or bars[0].time > start:
                continue
            first = start + (-start % sec)                       # first bar that opens at/after the answer
            win = [b for b in bars if b.time >= first]
            return win, max(1, horizon_min * 60 // sec)
        return [], 0

    def grade_pending(self, market_dir: Path) -> int:
        st, c = self.stats(), self.cfg
        cache: dict = {}
        graded = 0
        for pid, p in list(st["pending"].items()):
            bars, hz = self._window(p, market_dir, cache)
            if not hz or len(bars) < hz:
                continue                                         # grade only complete windows
            bars = bars[:hz]
            spread, atr = p["spread"], p["atr"] or abs(p["mid"]) * 0.001
            bid0 = bars[0].open                                  # price when the answer could first be acted on
            info, outcome = None, None
            if p.get("probs"):
                y = first_touch(bid0 + spread / 2, c["prob_k_atr"] * atr, bars, hz)
                if y:
                    info, outcome = brier_skill(p["probs"], y), y
            if p["decision"] in ("BUY", "SELL"):
                # same SL/TP distances the AI chose, re-anchored at the actual entry; also the mirror trade
                d_sl, d_tp = abs(p["entry"] - p["sl"]), abs(p["tp"] - p["entry"])
                results = {}
                for side in ("BUY", "SELL"):
                    entry = bid0 + spread if side == "BUY" else bid0
                    s2 = 1 if side == "BUY" else -1
                    sim = simulate(side, entry, entry - s2 * d_sl, entry + s2 * d_tp, bars, spread, hz)
                    if sim:
                        results[side] = (sim[0], clamp(sim[1], -1.2, 6.0) - (p.get("comm_price", 0) / d_sl if d_sl else 0))
                if len(results) < 2:
                    continue
                o, r = results[p["decision"]]
                alt = results["SELL" if p["decision"] == "BUY" else "BUY"][1]
                self._append("grade", id=pid, outcome=o, r=round(r, 3), points=round(r - c["hurdle_r"], 3),
                             points_alt=round(alt - c["hurdle_r"], 3), info=info, y=outcome)
            else:
                self._append("grade", id=pid, outcome="HOLD", r=0.0, points=0.0, info=info, y=outcome)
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
            if abs(move) < 0.05 * b["d1_atr"]:
                pts = 0.0                                          # flat day: no information either way
            else:
                y = 1.0 if move > 0 else 0.0
                pts = self.cfg["bias_points"] * (1 - 4 * (b["p_up"] - y) ** 2)   # proper; p=0.5 scores 0
            self._append("bias_grade", id=bid, move=round(move, 6), points=round(pts, 3))
            n += 1
        return n

    def track_symbols(self) -> list[str]:
        st = self.stats()
        return sorted({p["symbol"] for p in st["pending"].values()} | {b["symbol"] for b in st["pending_bias"].values()})

    # ---------------------------------------------------------------- strategies adapt by evidence
    def update_strategy_status(self):
        c = self.cfg
        table = self.strategy_table()
        tried = max(1, self.stats()["tried"])
        need = min(0.995, max(c["promote_prob"], 1 - 0.1 / tried))   # stricter as more candidates are tried
        active = [n for n, s in table.items() if s["status"] == "active"]
        for name, s in table.items():
            if s["status"] == "probation" and s["n"] >= c["promote_min_n"]:
                if s["p_edge"] >= need:
                    self._append("strategy", name=name, action="promote", status="active",
                                 reason=f"{s['n']} episodes, P(edge>0)={s['p_edge']:.2f} >= {need:.3f}")
                elif 1 - s["p_edge"] >= c["retire_prob"]:
                    self._append("strategy", name=name, action="retire", status="retired",
                                 reason=f"{s['n']} episodes, P(edge<0)={1 - s['p_edge']:.2f}")
            elif s["status"] == "active" and s["cusum"] > s["cusum_h"] and len(active) > 2:
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"CUSUM {s['cusum']:.1f} > {s['cusum_h']:.1f} (persistent losses)")
                active.remove(name)

    # ---------------------------------------------------------------- equal-weight decision
    def decide(self, req: dict, answers: dict[str, dict], record: bool = True) -> dict:
        d = self._decide(req, answers)
        if record:
            self._append("decision", req=req.get("id", ""), symbol=req.get("symbol", ""), decision=d["decision"],
                         mult=d["mult"], reason=d["reason"])
        return d

    def _decide(self, req: dict, answers: dict[str, dict]) -> dict:
        c = self.cfg
        board = self.board()
        active = [a for a in answers if a in board and not board[a]["benched"] and answers[a]["decision"] != "ERROR"]
        none = {"decision": "NONE", "sl": 0, "tp": 0, "mult": 1.0}
        if len(active) < 2:
            return {**none, "reason": "fewer than 2 valid active AIs"}
        n = {s: sum(answers[a]["decision"] == s for a in active) for s in ("BUY", "SELL")}
        need = c["min_votes"] if len(active) >= 3 else 2
        side = next((s for s, o in (("BUY", "SELL"), ("SELL", "BUY")) if n[s] >= need and n[s] > n[o]), None)
        if not side:
            return {**none, "reason": f"no majority (BUY {n['BUY']} / SELL {n['SELL']} of {len(active)})"}
        agree = [a for a in active if answers[a]["decision"] == side]
        entry = float(req["ask"] if side == "BUY" else req["bid"])
        lv = [normalize_levels(side, entry, answers[a].get("sl", 0), answers[a].get("tp", 0), float(req.get("atr", 0)),
                               float(req.get("sl_atr", 1.5)), float(req.get("tp_atr", 3.0))) for a in agree]
        sl, tp = sum(x[0] for x in lv) / len(lv), sum(x[1] for x in lv) / len(lv)
        notes, mult = [], 1.0
        # downward-only sizing on evidence
        tested = [board[a]["p_edge"] for a in agree if board[a]["episodes"] >= c["promote_min_n"]]
        if tested and sum(tested) / len(tested) < 0.5:
            mult = clamp(0.5 + sum(tested) / len(tested), 0.5, 1.0)
            notes.append(f"agreeing AIs' P(edge>0) {sum(tested) / len(tested):.2f}")
        table = self.strategy_table()
        weak = {s for a in agree for s in answers[a].get("strategies", [])
                if table.get(s, {}).get("n", 0) >= c["promote_min_n"] and table[s]["p_edge"] < 0.3}
        if weak:
            mult *= 0.75
            notes.append("weak strategies " + ",".join(sorted(weak)))
        # web provenance: unlisted sources, or a news-driven flip from no-trade
        doms = {d for a in agree for d in answers[a].get("sources", [])}
        bad = sorted(d for d in doms if not allowed_domain(d, self.allowlist))
        if bad:
            mult *= c["web_penalty_mult"]
            notes.append("non-allowlisted sources " + ",".join(bad[:3]))
        if self.last_decision(req.get("symbol", "")) != side and all(answers[a].get("sources") for a in agree):
            mult *= c["news_flip_mult"]
            notes.append("news-driven flip")
        mult = round(clamp(mult, 0.25, c["max_risk_mult"]), 2)
        digits = int(req.get("digits", 5))
        reason = f"{side} {len(agree)}/{len(active)} (equal weights)" + (" | " + "; ".join(notes) if notes else "")
        return {"decision": side, "sl": round(sl, digits), "tp": round(tp, digits), "mult": mult, "reason": reason}

    # ---------------------------------------------------------------- text for humans / research
    def scoreboard_text(self, include_baselines: bool = True) -> str:
        lines = []
        for name, b in self.board(include_baselines).items():
            pv = "-" if b["p_value"] is None else f"{b['p_value']:.3f}"
            info = "-" if b["info"] is None else f"{b['info']:+.3f}"
            lines.append(f"  {name:8s} {b['episodes']:4d} episodes | net {b['net_r']:+7.2f}R (mean {b['mean_r']:+.3f}) | "
                         f"P(edge>0) {b['p_edge']:.2f} | perm p {pv} | info {info} | bias {b['bias']:+.2f} | "
                         f"HOLD {b['hold_rate'] * 100:.0f}% | errors {b['error_rate'] * 100:.0f}%"
                         f"{' | BENCHED' if b['benched'] else ''}")
        return "\n".join(lines)

    def strategies_text(self, with_stats: bool = False) -> str:
        t = self.strategy_table()
        out = []
        for status in ("active", "probation"):
            for name, s in sorted(t.items()):
                if s["status"] == status:
                    st = f"  (n={s['n']}, mean {s['mean_r']:+.2f}R, P(edge>0) {s['p_edge']:.2f})" if with_stats else ""
                    out.append(f"  [{status.upper()}] {name}: {s['desc']}{st}")
        retired = [n for n, s in t.items() if s["status"] == "retired"]
        if retired:
            out.append("  RETIRED (do not use): " + ", ".join(sorted(retired)))
        return "\n".join(out)

    def own_summary(self, ai: str) -> str:
        b = self.board().get(ai)
        if not b:
            return "  (no data)"
        return (f"  {b['episodes']} graded trade episodes, mean {b['mean_r']:+.3f}R net, "
                f"{b['n_info']} graded probability forecasts (avg skill {b['info'] if b['info'] is not None else 'n/a'}), "
                f"HOLD rate {b['hold_rate'] * 100:.0f}%")

    def learning_context(self, ai: str, symbol: str, brief: str = "", lessons: str = "") -> str:
        """De-anchored context: no scoreboard, no rivals, no scoring formula (research report P1)."""
        s = "=== CONTEXT ===\n"
        s += "STRATEGY LIBRARY (tag the ones your call is based on):\n" + self.strategies_text() + "\n"
        if brief:
            s += ("MARKET NOTES from automated web research (UNVERIFIED - may be wrong or outdated; "
                  "do your own analysis):\n" + brief[:1500] + "\n")
        if lessons:
            s += "YOUR OWN NOTES FROM YOUR DAILY REVIEW:\n" + lessons[:800] + "\n"
        return s + "=== END CONTEXT ===\n\n"

    def output_extra(self, req: dict) -> str:
        k = self.cfg["prob_k_atr"]
        atr = float(req.get("atr", 0) or 0)
        hours = int(req.get("max_hold_minutes", self.cfg["horizon_minutes"])) / 60
        dist = f" (= {k * atr:.{int(req.get('digits', 5))}f})" if atr else ""
        return ("\nADDITIONAL REQUIRED LINES (right after TAKE_PROFIT):\n"
                "STRATEGIES: 1-3 names from the strategy library this call is based on, comma separated (NONE for HOLD)\n"
                f"P_UP: probability 0-1 that price rises {k:g} x ATR(M15){dist} BEFORE it falls {k:g} x ATR, within {hours:g} h\n"
                f"P_DOWN: probability 0-1 that price falls {k:g} x ATR BEFORE it rises {k:g} x ATR, within {hours:g} h\n"
                "P_NEITHER: probability 0-1 that neither happens (P_UP + P_DOWN + P_NEITHER = 1)\n"
                "SOURCES: domains of web pages you relied on, comma separated (NONE if you used no web sources)\n"
                "Give your honest probabilities: they are scored with a proper scoring rule, so exaggerating "
                "never helps.\n")

    # ---------------------------------------------------------------- daily research
    def record_biases(self, date: str, ai: str, biases: dict[str, float], market_dir: Path):
        for sym, p_up in biases.items():
            key = file_key(sym)
            m15 = read_bars(Path(market_dir) / f"{key}_M15.csv", drop_forming=False)
            d1 = read_bars(Path(market_dir) / f"{key}_D1.csv", drop_forming=False)
            if not m15 or len(d1) < 16:
                continue
            self._append("bias", id=f"{date}:{ai}:{sym}", ai=ai, symbol=sym, market_key=key,
                         p_up=round(clamp(float(p_up), 0.0, 1.0), 3), entry=m15[-1].close,
                         d1_bar_time=d1[-1].time, d1_atr=atr_from_bars(d1[:-1]))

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

        log = {"added": [], "removed": [], "strategies": []}
        wl = list(current)
        for sym, who in sorted(tally("remove").items(), key=lambda kv: -len(kv[1])):
            if sym in wl and len(who) >= votes_needed and len(wl) > 1:
                wl.remove(sym)
                log["removed"].append(f"{sym} ({', '.join(sorted(who))})")
        for sym, who in sorted(tally("add").items(), key=lambda kv: -len(kv[1])):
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
            if st_ in ("active", "probation") and len(who) >= votes_needed and (st_ == "probation" or active_n > 2):
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"research vote ({', '.join(sorted(who))})")
                active_n -= st_ == "active"
                log["strategies"].append(f"retired {name}")
        table = self.strategy_table()
        probation = sum(1 for s in table.values() if s["status"] == "probation")
        live = sum(1 for s in table.values() if s["status"] in ("active", "probation"))
        for a, r in voters.items():
            ns = r.get("new_strategy")
            if not ns or probation >= self.cfg["max_probation"] or live >= self.cfg["max_strategies"]:
                continue
            name, desc = strat_name(ns[0]), ns[1].strip()[:400]
            if len(name) < 3 or not desc:
                continue
            cur = table.get(name)
            if cur and cur["status"] in ("active", "probation"):
                continue
            self._append("strategy", name=name, action="revive" if cur else "add", status="probation", desc=desc, by=a)
            table[name] = {"status": "probation"}
            probation += 1
            live += 1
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


def parse_probs(text: str) -> dict | None:
    """P_UP / P_DOWN / P_NEITHER as probabilities (0-1 or 0-100 %); normalised to sum 1."""
    out = {}
    for key, cls in (("P_UP", "UP"), ("P_DOWN", "DOWN"), ("P_NEITHER", "NEITHER")):
        m = re.findall(rf"{key}\s*[:=\-]\s*\**\s*([0-9]*\.?[0-9]+)\s*(%?)", text or "", re.I)
        if not m:
            return None
        v = float(m[-1][0])
        if m[-1][1] == "%" or v > 1:
            v /= 100
        out[cls] = clamp(v, 0.0, 1.0)
    s = sum(out.values())
    if s <= 0:
        return None
    return {k: round(v / s, 4) for k, v in out.items()}


def parse_sources(text: str) -> list[str]:
    m = re.findall(r"SOURCES?\s*[:\-]\s*\**\s*([^\n]*)", text or "", re.I)
    if not m or m[-1].strip().upper().startswith("NONE"):
        return []
    return sorted({d for d in (domain_of(x) for x in re.split(r"[,\s]+", m[-1])) if "." in d})[:10]


def _field(text: str, name: str) -> str:
    m = re.findall(rf"^[\s\*\-#]*{name}\s*[:\-]\s*\**\s*(.*)$", text or "", re.I | re.M)
    return m[-1].strip().strip("*").strip() if m else ""


def _symbols(value: str) -> list[str]:
    if not value or value.upper().startswith("NONE"):
        return []
    return [s for s in (norm_symbol(x) for x in re.split(r"[,\s;/]+", value)) if 3 <= len(s) <= 12]


WORD_BIAS = {"BULLISH": 0.6, "BEARISH": 0.4, "NEUTRAL": 0.5}


def parse_research(text: str) -> dict:
    """Parse the structured block at the end of a daily research answer."""
    out = {"ok": False, "summary": "", "bias": {}, "add": [], "remove": [], "new_strategy": None,
           "retire": [], "lessons": []}
    if not text or "WATCHLIST_ADD" not in text.upper():
        return out
    out["ok"] = True
    m = re.search(r"MARKET_SUMMARY\s*[:\-]\s*(.*?)(?=^\s*[\*#\-]*\s*BIAS\s*[:\-])", text, re.I | re.S | re.M)
    out["summary"] = (m.group(1).strip() if m else "")[:1500]
    for sym, val in re.findall(r"BIAS\s*[:\-]\s*\**\s*([A-Za-z0-9._]+)\s*=\s*([0-9]*\.?[0-9]+%?|BULLISH|BEARISH|NEUTRAL)",
                               text, re.I):
        v = val.upper()
        if v in WORD_BIAS:
            p = WORD_BIAS[v]
        else:
            p = float(v.rstrip("%"))
            p = p / 100 if (v.endswith("%") or p > 1) else p
        out["bias"][norm_symbol(sym)] = clamp(p, 0.0, 1.0)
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
                    break
                continue
            if re.match(r"\s*(sources?|references?)\s*:", ln, re.I):
                break
            out["lessons"].append(ln.strip(" -*\t•"))
            if len(out["lessons"]) == 5:
                break
    return out
