"""
Learning engine for the AI TriVote bridge.

Everything here is computed by the bridge from REAL PRICE DATA exported by the EA.
The AIs only ever send text; nothing they write can change a score:

  * every AI call is stored as a "prediction" in a hash-chained ledger (state/ledger.jsonl)
    at the moment it is made - entry price comes from the EA's bid/ask, not from the AI;
  * predictions are graded later against the actual M15 bars that came AFTER the call
    (virtual trade with spread, SL hit first if a bar touches both = conservative);
  * HOLD is not a free pass: missing a clean move costs points, sitting out chop earns a little;
  * all scores, weights and strategy statuses are re-derived by replaying the ledger, so there is
    no "score" field anyone could edit; a modified ledger fails the hash check and the bridge stops.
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

DEFAULT_LEARNING = {
    "horizon_bars": 16,          # M15 bars a virtual trade may run (16 = 4 hours)
    "min_votes": 2,              # active AIs that must agree
    "weight_window": 40,         # recent graded calls used for weights
    "weight_min": 0.25,
    "weight_max": 2.0,
    "weight_prior": 10,          # evidence needed before weights move much
    "bench_after": 20,           # graded calls before an AI can be benched
    "bench_below": -0.30,        # benched if recent average points per call is below this
    "hold_penalty": 0.30,        # starting HOLD penalty (missed clean move) until the market rate is known
    "hold_bonus": 0.05,          # HOLD in chop
    "passivity_cost": 0.15,      # auto-tune the HOLD penalty so "always HOLD" costs ~this per call
    "hold_penalty_min": 0.15,
    "hold_penalty_max": 0.80,
    "clean_window": 300,         # recent market windows used to measure how often clean moves happen
    "lean_factor": 0.25,         # HOLD + LEAN is graded as a quarter-size virtual trade
    "passive_hold_rate": 0.85,   # flagged PASSIVE when holding more than this share of recent calls
    "drought_decisions": 48,     # consecutive no-trade decisions before drought mode
    "drought_lead_conf": 65,     # drought mode: the leading AI needs at least this confidence
    "drought_risk_mult": 0.5,    # drought mode trades at half size
    "error_penalty": 0.20,       # no valid answer
    "max_risk_mult": 1.5,        # cap on the lot multiplier sent to the EA
    "max_strategies": 14,        # active + probation
    "probation_trades": 8,
    "retire_window": 20,
    "bias_points": 0.30,         # daily research bias call right / wrong
}

STRAT_NAME_RE = re.compile(r"[^a-z0-9_]+")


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


def clean_move(entry: float, atr: float, spread: float, bars: list[Bar], horizon: int):
    """Did a clean 1.5 ATR move (before a 1 ATR adverse move) happen in either direction?
    True / False, or None while the window is still open."""
    atr = atr or abs(entry) * 0.001
    half = spread / 2
    up = simulate("BUY", entry + half, entry - atr, entry + 1.5 * atr, bars, spread, horizon)
    dn = simulate("SELL", entry - half, entry + atr, entry - 1.5 * atr, bars, spread, horizon)
    if (up and up[0] == "TP") or (dn and dn[0] == "TP"):
        return True
    if up and dn:
        return False
    return None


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

    # ---------------------------------------------------------------- replay (single source of truth)
    def stats(self) -> dict:
        if self._cache is not None:
            return self._cache
        ai = {a: {"pts": [], "trades": 0, "wins": 0, "total": 0.0, "calls": []} for a in self.ais}
        strategies: dict[str, dict] = {}
        combos: dict[str, list[float]] = {}
        symbols: dict[str, dict[str, list[float]]] = {}
        preds: dict[str, dict] = {}
        biases: dict[str, dict] = {}
        watchlist = None
        last_research = ""
        cleans: list[bool] = []
        decisions: list[str] = []

        for e in self.ledger.entries:
            t = e["t"]
            if t == "strategy":
                s = strategies.setdefault(e["name"], {"samples": [], "since": e["ts"], "desc": "", "by": ""})
                if e["action"] in ("add", "revive"):
                    s.update(status=e.get("status", "probation"), desc=e.get("desc", s["desc"]),
                             by=e.get("by", ""), since=e["ts"], samples=[])
                else:
                    s["status"] = e.get("status", s.get("status"))
            elif t == "prediction":
                preds[e["id"]] = dict(e)
            elif t == "grade":
                p = preds.get(e["id"])
                if not p:
                    continue
                p["graded"] = e
                if e.get("clean") is not None:
                    cleans.append(bool(e["clean"]))
                name = p["ai"]
                a = ai.setdefault(name, {"pts": [], "trades": 0, "wins": 0, "total": 0.0, "calls": []})
                a["pts"].append(e["points"])
                a["total"] += e["points"]
                a["calls"].append((p, e))
                if p["decision"] in ("BUY", "SELL"):
                    a["trades"] += 1
                    a["wins"] += e["r"] > 0
                    symbols.setdefault(p["symbol"], {}).setdefault(name, []).append(e["r"])
                    used = [s for s in p.get("strategies", []) if s in strategies]
                    for s in used:
                        if e["ts"] >= strategies[s]["since"]:
                            strategies[s]["samples"].append(e["r"])
                    if len(used) >= 2:
                        combos.setdefault("+".join(sorted(used)), []).append(e["r"])
            elif t == "bias":
                biases[e["id"]] = dict(e)
            elif t == "bias_grade":
                b = biases.get(e["id"])
                if not b:
                    continue
                b["graded"] = e
                a = ai.setdefault(b["ai"], {"pts": [], "trades": 0, "wins": 0, "total": 0.0, "calls": []})
                a["pts"].append(e["points"])
                a["total"] += e["points"]
            elif t == "decision":
                decisions.append(e["decision"])
            elif t == "watchlist":
                watchlist = e["symbols"]
            elif t == "research":
                last_research = e["date"]

        self._cache = {
            "ai": ai, "strategies": strategies, "combos": combos, "symbols": symbols,
            "pending": {k: v for k, v in preds.items() if "graded" not in v},
            "pending_bias": {k: v for k, v in biases.items() if "graded" not in v},
            "watchlist": watchlist, "last_research": last_research,
            "cleans": cleans, "decisions": decisions,
        }
        return self._cache

    # ---------------------------------------------------------------- scoreboard & weights
    def board(self) -> dict[str, dict]:
        c, st = self.cfg, self.stats()
        out = {}
        for name in self.ais:
            a = st["ai"].get(name, {"pts": [], "trades": 0, "wins": 0, "total": 0.0, "calls": []})
            last = [p["decision"] for p, _ in a.get("calls", [])[-c["weight_window"]:] if p["decision"] != "ERROR"]
            hold_rate = sum(d == "HOLD" for d in last) / len(last) if last else 0.0
            recent = a["pts"][-c["weight_window"]:]
            avg = sum(recent) / len(recent) if recent else 0.0
            # shrink toward 0 while there is little evidence: 1 lucky call can't buy a big weight
            shrunk = sum(recent) / (len(recent) + c["weight_prior"]) if recent else 0.0
            out[name] = {
                "total": round(a["total"], 2), "n": len(a["pts"]), "recent_avg": round(avg, 3),
                "trades": a["trades"], "win_rate": round(a["wins"] / a["trades"], 3) if a["trades"] else 0.0,
                "weight": round(clamp(1 + shrunk, c["weight_min"], c["weight_max"]), 3),
                "benched": len(recent) >= c["bench_after"] and avg < c["bench_below"],
                "hold_rate": round(hold_rate, 3),
                "passive": len(last) >= c["bench_after"] and hold_rate > c["passive_hold_rate"],
            }
        # never bench so many that fewer than 2 AIs can vote
        active = [n for n in out if not out[n]["benched"]]
        for n in sorted(out, key=lambda k: out[k]["recent_avg"], reverse=True):
            if len(active) >= 2:
                break
            if out[n]["benched"]:
                out[n]["benched"] = False
                active.append(n)
        return out

    def clean_rate(self) -> float | None:
        cl = self.stats()["cleans"][-self.cfg["clean_window"]:]
        return sum(cl) / len(cl) if len(cl) >= 30 else None

    def hold_penalty(self) -> float:
        """Penalty for HOLD when a clean move was missed, tuned so that always-HOLD loses ~passivity_cost/call:
        EV(hold) = -pen*m + bonus*(1-m) = -passivity_cost  ->  pen = (passivity_cost + bonus*(1-m)) / m"""
        c, m = self.cfg, self.clean_rate()
        if not m:
            return c["hold_penalty"]
        return round(clamp((c["passivity_cost"] + c["hold_bonus"] * (1 - m)) / m,
                           c["hold_penalty_min"], c["hold_penalty_max"]), 3)

    def drought(self) -> int:
        """Consecutive decisions (all symbols) without a trade."""
        n = 0
        for d in reversed(self.stats()["decisions"]):
            if d in ("BUY", "SELL"):
                break
            n += 1
        return n

    def strategy_table(self) -> dict[str, dict]:
        out = {}
        for name, s in self.stats()["strategies"].items():
            smp = s["samples"]
            out[name] = {"status": s.get("status", "probation"), "desc": s["desc"], "n": len(smp),
                         "avg_r": round(sum(smp) / len(smp), 3) if smp else 0.0,
                         "recent_r": round(sum(smp[-20:]) / len(smp[-20:]), 3) if smp else 0.0}
        return out

    # ---------------------------------------------------------------- record calls
    def record_calls(self, req: dict, answers: dict[str, dict]):
        """answers: {ai: {"decision","confidence","sl","tp","strategies"}} - stored BEFORE any outcome is known."""
        bid, ask = float(req.get("bid", 0)), float(req.get("ask", 0))
        known = self.strategy_table()
        for name, a in answers.items():
            dec = a["decision"]
            pid = f"{req['id']}:{name}"
            if dec == "ERROR":
                self._append("prediction", id=pid, req=req["id"], ai=name, symbol=req["symbol"], decision="ERROR",
                             server_time=int(req.get("server_time", 0)))
                self._append("grade", id=pid, outcome="ERROR", r=0.0, points=-self.cfg["error_penalty"])
                continue
            entry = ask if dec == "BUY" else bid if dec == "SELL" else (bid + ask) / 2
            sl, tp = a.get("sl", 0.0), a.get("tp", 0.0)
            if dec in ("BUY", "SELL"):
                sl, tp = normalize_levels(dec, entry, sl, tp, float(req.get("atr", 0)),
                                          float(req.get("sl_atr", 1.5)), float(req.get("tp_atr", 3.0)))
            strats = [s for s in a.get("strategies", []) if known.get(s, {}).get("status") in ("active", "probation")]
            lean = a.get("lean", "NONE") if dec == "HOLD" else "NONE"
            self._append("prediction", id=pid, req=req["id"], ai=name, symbol=req["symbol"],
                         market_key=req.get("market_key", file_key(req["symbol"])), decision=dec,
                         confidence=int(a.get("confidence", 0)), entry=entry, sl=sl, tp=tp,
                         spread=max(ask - bid, 0.0), atr=float(req.get("atr", 0)),
                         server_time=int(req.get("server_time", 0)),
                         bar_seconds=int(req.get("bar_seconds", 900)), strategies=strats[:3], lean=lean,
                         sl_atr=float(req.get("sl_atr", 1.5)), tp_atr=float(req.get("tp_atr", 3.0)))

    # ---------------------------------------------------------------- grading (real prices only)
    def grade_pending(self, market_dir: Path) -> int:
        st, c = self.stats(), self.cfg
        cache: dict[str, list[Bar]] = {}
        graded = 0
        for pid, p in list(st["pending"].items()):
            key = p.get("market_key") or file_key(p["symbol"])
            if key not in cache:
                cache[key] = read_bars(Path(market_dir) / f"{key}_M15.csv")
            start = p["server_time"] - p["server_time"] % p.get("bar_seconds", 900)
            bars = [b for b in cache[key] if b.time >= start]
            mid = p["entry"] if p["decision"] == "HOLD" else \
                (p["entry"] - p["spread"] / 2 if p["decision"] == "BUY" else p["entry"] + p["spread"] / 2)
            clean = clean_move(mid, p["atr"], p["spread"], bars, c["horizon_bars"])
            if p["decision"] in ("BUY", "SELL"):
                res = simulate(p["decision"], p["entry"], p["sl"], p["tp"], bars, p["spread"], c["horizon_bars"])
                if not res:
                    continue
                outcome, r = res
                r = clamp(r, -1.2, 6.0)
                pts = r * (0.5 + p["confidence"] / 200)
            else:  # HOLD: missed a clean move? + its LEAN as a quarter-size virtual trade
                if clean is None:
                    continue
                lean, lean_r = p.get("lean", "NONE"), 0.0
                if lean in ("BUY", "SELL"):
                    le = p["entry"] + (p["spread"] / 2 if lean == "BUY" else -p["spread"] / 2)
                    lsl, ltp = normalize_levels(lean, le, 0, 0, p["atr"], p.get("sl_atr", 1.5), p.get("tp_atr", 3.0))
                    lres = simulate(lean, le, lsl, ltp, bars, p["spread"], c["horizon_bars"])
                    if not lres:
                        continue
                    lean_r = clamp(lres[1], -1.2, 6.0)
                pen = self.hold_penalty()
                outcome = "HOLD_MISSED" if clean else "HOLD_OK"
                r = lean_r
                pts = (-pen if clean else c["hold_bonus"]) + c["lean_factor"] * lean_r
            self._append("grade", id=pid, outcome=outcome, r=round(r, 3), points=round(pts, 3), clean=clean)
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
            thr = 0.25 * b["d1_atr"]
            bp = self.cfg["bias_points"]
            if b["bias"] == "NEUTRAL":
                pts = bp / 3 if abs(move) < thr else -bp / 3
            else:
                sign = 1 if b["bias"] == "BULLISH" else -1
                pts = bp if move * sign > thr else (-bp if move * sign < -thr else 0.0)
            self._append("bias_grade", id=bid, move=round(move, 6), points=round(pts, 3))
            n += 1
        return n

    def track_symbols(self) -> list[str]:
        st = self.stats()
        syms = {p["symbol"] for p in st["pending"].values()} | {b["symbol"] for b in st["pending_bias"].values()}
        return sorted(syms)

    # ---------------------------------------------------------------- strategies adapt by points
    def update_strategy_status(self):
        c = self.cfg
        table = self.strategy_table()
        active = [n for n, s in table.items() if s["status"] == "active"]
        for name, s in table.items():
            if s["status"] == "probation" and s["n"] >= c["probation_trades"]:
                if s["avg_r"] > 0.05:
                    self._append("strategy", name=name, action="promote", status="active",
                                 reason=f"{s['n']} trades avg {s['avg_r']:+.2f}R")
                elif s["avg_r"] < -0.2:
                    self._append("strategy", name=name, action="retire", status="retired",
                                 reason=f"probation failed: {s['n']} trades avg {s['avg_r']:+.2f}R")
            elif s["status"] == "active" and s["n"] >= c["retire_window"] and s["recent_r"] < -0.15 \
                    and len(active) > 2:
                self._append("strategy", name=name, action="retire", status="retired",
                             reason=f"last {c['retire_window']} trades avg {s['recent_r']:+.2f}R")
                active.remove(name)

    # ---------------------------------------------------------------- weighted decision
    def decide(self, req: dict, answers: dict[str, dict], record: bool = True) -> dict:
        d = self._decide(req, answers)
        if record:
            self._append("decision", req=req.get("id", ""), symbol=req.get("symbol", ""), decision=d["decision"],
                         mode=d.get("mode", "normal"))
        return d

    def _drought_trade(self, req, answers, board, active):
        """Safe fallback after a long no-trade streak: one confident AI + one supporting vote or lean,
        nobody against, half size."""
        c = self.cfg
        for side, opp in (("BUY", "SELL"), ("SELL", "BUY")):
            leads = [a for a in active if answers[a]["decision"] == side
                     and answers[a].get("confidence", 0) >= c["drought_lead_conf"] and board[a]["weight"] >= 0.95]
            support = [a for a in active if a not in leads and (answers[a]["decision"] == side or
                       (answers[a]["decision"] == "HOLD" and answers[a].get("lean") == side))]
            against = [a for a in active if answers[a]["decision"] == opp or
                       (answers[a]["decision"] == "HOLD" and answers[a].get("lean") == opp)]
            if leads and len(leads) + len(support) >= 2 and not against:
                return side, leads, support
        return None

    def _decide(self, req: dict, answers: dict[str, dict]) -> dict:
        board = self.board()
        table = self.strategy_table()
        active = [a for a in answers if a in board and not board[a]["benched"] and answers[a]["decision"] != "ERROR"]
        if len(active) < 2:
            return {"decision": "NONE", "sl": 0, "tp": 0, "mult": 1.0, "reason": "fewer than 2 valid active AIs"}
        need = self.cfg["min_votes"] if len(active) >= 3 else 2
        side_n = {s: sum(answers[a]["decision"] == s for a in active) for s in ("BUY", "SELL")}
        side_w = {s: sum(board[a]["weight"] for a in active if answers[a]["decision"] == s) for s in ("BUY", "SELL")}
        side, mode = None, "normal"
        for s, o in (("BUY", "SELL"), ("SELL", "BUY")):
            if side_n[s] >= need and side_w[s] > side_w[o]:
                side = s
        dry = self.drought()
        if not side and dry >= self.cfg["drought_decisions"]:
            dt_ = self._drought_trade(req, answers, board, active)
            if dt_:
                side, mode = dt_[0], "drought"
        if not side:
            return {"decision": "NONE", "sl": 0, "tp": 0, "mult": 1.0, "mode": "normal",
                    "reason": f"no weighted majority (BUY {side_n['BUY']}/{side_w['BUY']:.2f} "
                              f"SELL {side_n['SELL']}/{side_w['SELL']:.2f}); {dry} decisions without a trade"}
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
        used = {s for a in agree for s in answers[a].get("strategies", []) if table.get(s, {}).get("n", 0) >= 5}
        strat_r = sum(table[s]["avg_r"] for s in used) / len(used) if used else 0.0
        mult = clamp((wsum / len(agree)) * (1 + 0.3 * math.tanh(2 * strat_r)), 0.5, self.cfg["max_risk_mult"])
        if mode == "drought":
            mult = round(clamp(mult * self.cfg["drought_risk_mult"], 0.1, 0.75), 2)
        digits = int(req.get("digits", 5))
        reason = f"{side} {len(agree)}/{len(active)} weight {side_w[side]:.2f} vs " \
                 f"{side_w['SELL' if side == 'BUY' else 'BUY']:.2f}"
        if mode == "drought":
            reason = f"DROUGHT MODE after {dry} no-trade decisions: {side} by " + ", ".join(agree) + \
                     " + lean support, nobody against, half size"
        if used:
            reason += " | strategies " + ", ".join(f"{s}({table[s]['avg_r']:+.2f}R)" for s in sorted(used))
        return {"decision": side, "sl": round(sl, digits), "tp": round(tp, digits), "mult": round(mult, 2),
                "reason": reason, "mode": mode}

    # ---------------------------------------------------------------- prompt context (in-context learning)
    def scoreboard_text(self) -> str:
        lines = []
        for name, b in sorted(self.board().items(), key=lambda kv: kv[1]["total"], reverse=True):
            lines.append(f"  {name:8s} {b['total']:+8.2f} pts | recent avg {b['recent_avg']:+.2f}/call | "
                         f"{b['trades']} trades, win {b['win_rate'] * 100:.0f}% | HOLD {b['hold_rate'] * 100:.0f}% | "
                         f"weight {b['weight']:.2f}"
                         f"{' | PASSIVE (holding too often - it is costing points)' if b['passive'] else ''}"
                         f"{' | BENCHED (votes ignored until it improves)' if b['benched'] else ''}")
        return "\n".join(lines)

    def strategies_text(self) -> str:
        t = self.strategy_table()
        out = []
        for status in ("active", "probation"):
            for name, s in sorted(t.items(), key=lambda kv: kv[1]["avg_r"], reverse=True):
                if s["status"] == status:
                    out.append(f"  [{status.upper()}] {name}: {s['desc']}  (n={s['n']}, avg {s['avg_r']:+.2f}R)")
        retired = [n for n, s in t.items() if s["status"] == "retired"]
        if retired:
            out.append("  RETIRED (do not use): " + ", ".join(sorted(retired)))
        combos = sorted(((k, v) for k, v in self.stats()["combos"].items() if len(v) >= 3),
                        key=lambda kv: sum(kv[1]) / len(kv[1]), reverse=True)[:5]
        if combos:
            out.append("  Best stacked combos: " + "; ".join(
                f"{k} (n={len(v)}, avg {sum(v) / len(v):+.2f}R)" for k, v in combos))
        return "\n".join(out)

    def recent_calls_text(self, ai: str, n: int = 8) -> str:
        calls = self.stats()["ai"].get(ai, {}).get("calls", [])[-n:]
        if not calls:
            return "  (no graded calls yet)"
        out = []
        for p, g in calls:
            when = time.strftime("%m-%d %H:%M", time.gmtime(p.get("server_time", 0)))
            strat = ",".join(p.get("strategies", [])) or "-"
            out.append(f"  {when} {p['symbol']} {p['decision']} conf {p.get('confidence', 0)} -> {g['outcome']} "
                       f"{g['r']:+.2f}R = {g['points']:+.2f} pts [{strat}]")
        return "\n".join(out)

    def symbol_text(self, symbol: str) -> str:
        per = self.stats()["symbols"].get(symbol, {})
        if not per:
            return "  (no graded trades on this symbol yet)"
        return "  " + " | ".join(f"{a}: {len(r)} trades avg {sum(r) / len(r):+.2f}R" for a, r in per.items())

    def scoring_rules_text(self) -> str:
        c = self.cfg
        return (f"  Points are computed by the bridge from REAL prices after your call; nothing you write can "
                f"change them.\n"
                f"  BUY/SELL = virtual trade from the current bid/ask with your SL/TP (sane limits 0.5-3 ATR SL, "
                f"0.5-6 ATR TP; otherwise the default 1.5/3 ATR is used), max {c['horizon_bars']} M15 bars, spread "
                f"included, a bar touching both SL and TP counts as SL. Points = R x (0.5 + confidence/200).\n"
                f"  HOLD = {-self.hold_penalty():+.2f} if a clean 1.5 ATR move happened that you missed "
                f"(auto-tuned so that always holding loses ~{c['passivity_cost']:.2f}/call), "
                f"{c['hold_bonus']:+.2f} if the market chopped. HOLD is NOT a safe place to hide.\n"
                f"  With HOLD you must give a LEAN (BUY/SELL/NONE): it is graded as a {c['lean_factor']:.2f}-size "
                f"virtual trade and can trigger a half-size trade in drought mode.\n"
                f"  No valid answer = {-c['error_penalty']:+.2f}. "
                f"Votes are weighted by recent points; AIs with poor recent points get benched.")

    def learning_context(self, ai: str, symbol: str, brief: str = "", lessons: str = "") -> str:
        s = "=== LEARNING CONTEXT (scoring system - read only) ===\n"
        s += "SCOREBOARD:\n" + self.scoreboard_text() + "\n"
        s += f"YOUR LAST GRADED CALLS ({ai}):\n" + self.recent_calls_text(ai) + "\n"
        s += f"PERFORMANCE ON {symbol}:\n" + self.symbol_text(symbol) + "\n"
        s += "STRATEGY LIBRARY (points decide which survive):\n" + self.strategies_text() + "\n"
        s += "SCORING RULES:\n" + self.scoring_rules_text() + "\n"
        dry = self.drought()
        if dry >= self.cfg["drought_decisions"]:
            s += (f"SYSTEM STATUS: DROUGHT - {dry} decisions in a row without a trade. A half-size trade is taken "
                  f"when one AI calls BUY/SELL with confidence >= {self.cfg['drought_lead_conf']} and another AI "
                  f"agrees or LEANS the same way, with nobody against. If you see a real edge, say so.\n")
        else:
            s += f"SYSTEM STATUS: {dry} decisions since the last trade.\n"
        if brief:
            s += "TODAY'S RESEARCH BRIEF (from all three AIs):\n" + brief[:1800] + "\n"
        if lessons:
            s += "YOUR OWN LESSONS FROM THE DAILY REVIEW:\n" + lessons[:900] + "\n"
        return s + "=== END LEARNING CONTEXT ===\n\n"

    @staticmethod
    def output_extra() -> str:
        return ("\nADDITIONAL REQUIRED LINES (put them right after TAKE_PROFIT):\n"
                "STRATEGIES: 1-3 names from the strategy library that this call is based on, comma separated "
                "(you may stack strategies for confluence; use NONE for HOLD)\n"
                "LEAN: BUY or SELL or NONE   (required with HOLD: the side you would take if you had to)\n")

    # ---------------------------------------------------------------- daily research
    def record_biases(self, date: str, ai: str, biases: dict[str, str], market_dir: Path):
        for sym, bias in biases.items():
            key = file_key(sym)
            m15 = read_bars(Path(market_dir) / f"{key}_M15.csv", drop_forming=False)
            d1 = read_bars(Path(market_dir) / f"{key}_D1.csv", drop_forming=False)
            if not m15 or len(d1) < 16:
                continue
            self._append("bias", id=f"{date}:{ai}:{sym}", ai=ai, symbol=sym, market_key=key, bias=bias,
                         entry=m15[-1].close, d1_bar_time=d1[-1].time, d1_atr=atr_from_bars(d1[:-1]))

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
        adds = sorted(tally("add").items(), key=lambda kv: (-len(kv[1]), -sum(board[a]["weight"] for a in kv[1])))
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
        for a, r in voters.items():
            ns = r.get("new_strategy")
            if not ns or live >= self.cfg["max_strategies"]:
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


def _field(text: str, name: str) -> str:
    m = re.findall(rf"^[\s\*\-#]*{name}\s*[:\-]\s*\**\s*(.*)$", text or "", re.I | re.M)
    return m[-1].strip().strip("*").strip() if m else ""


def _symbols(value: str) -> list[str]:
    if not value or value.upper().startswith("NONE"):
        return []
    return [s for s in (norm_symbol(x) for x in re.split(r"[,\s;/]+", value)) if 3 <= len(s) <= 12]


def parse_research(text: str) -> dict:
    """Parse the structured block at the end of a daily research answer."""
    out = {"ok": False, "summary": "", "bias": {}, "add": [], "remove": [], "new_strategy": None,
           "retire": [], "lessons": []}
    if not text or "WATCHLIST_ADD" not in text.upper():
        return out
    out["ok"] = True
    m = re.search(r"MARKET_SUMMARY\s*[:\-]\s*(.*?)(?=^\s*[\*#\-]*\s*BIAS\s*[:\-])", text, re.I | re.S | re.M)
    out["summary"] = (m.group(1).strip() if m else "")[:1500]
    for sym, bias in re.findall(r"BIAS\s*[:\-]\s*\**\s*([A-Za-z0-9._]+)\s*=\s*(BULLISH|BEARISH|NEUTRAL)", text, re.I):
        out["bias"][norm_symbol(sym)] = bias.upper()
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
            out["lessons"].append(ln.strip(" -*\t\u2022"))
            if len(out["lessons"]) == 5:
                break
    return out
