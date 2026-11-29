"""Run:  python3 -m unittest discover -s tests -v   (from the bridge folder)"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning import (Bar, Brain, LedgerTampered, normalize_levels, parse_lean, parse_research,  # noqa: E402
                      parse_strategies, simulate)

T0 = 1_764_400_000 - 1_764_400_000 % 900   # an M15 bar open (server-time seconds)


def write_bars(path: Path, bars, forming=True):
    rows = ["time,open,high,low,close"] + [f"{b.time},{b.open},{b.high},{b.low},{b.close}" for b in bars]
    if forming:  # EA always exports the forming bar last; the bridge must ignore it
        last = bars[-1]
        rows.append(f"{last.time + 900},{last.close},{last.close},{last.close},{last.close}")
    path.write_text("\n".join(rows) + "\n")


def req(rid, sym="EURUSD", bid=1.1000, ask=1.1001, atr=0.0010, t=T0):
    return {"id": rid, "symbol": sym, "market_key": sym, "bid": str(bid), "ask": str(ask), "atr": str(atr),
            "server_time": str(t + 10), "bar_seconds": "900", "sl_atr": "1.5", "tp_atr": "3.0", "digits": "5"}


def ans(dec, conf=80, sl=0.0, tp=0.0, strategies=(), lean="NONE"):
    return {"decision": dec, "confidence": conf, "sl": sl, "tp": tp, "strategies": list(strategies), "lean": lean}


class TestSimulate(unittest.TestCase):
    def test_buy_tp_sl_both_timeout(self):
        up = [Bar(T0, 1.1, 1.1035, 1.0995, 1.103)]
        out, r = simulate("BUY", 1.1, 1.098, 1.103, up, 0.0001, 16)
        self.assertEqual(out, "TP")
        self.assertAlmostEqual(r, 1.5)
        down = [Bar(T0, 1.1, 1.1005, 1.0975, 1.098)]
        self.assertEqual(simulate("BUY", 1.1, 1.098, 1.103, down, 0.0001, 16), ("SL", -1.0))
        both = [Bar(T0, 1.1, 1.104, 1.097, 1.1)]   # touches both -> conservative SL
        self.assertEqual(simulate("BUY", 1.1, 1.098, 1.103, both, 0.0001, 16), ("SL", -1.0))
        flat = [Bar(T0 + i * 900, 1.1, 1.1005, 1.0995, 1.1005) for i in range(3)]
        self.assertIsNone(simulate("BUY", 1.1, 1.098, 1.103, flat, 0.0001, 16))   # not enough data yet
        res = simulate("BUY", 1.1, 1.098, 1.103, flat, 0.0001, 3)
        self.assertEqual(res[0], "TIME")
        self.assertAlmostEqual(res[1], 0.25)

    def test_sell_pays_spread(self):
        # SELL exits on ask = bid + spread: bid low 1.0970 + spread 0.0002 = 1.0972 > TP 1.0971 -> not hit
        bars = [Bar(T0, 1.1, 1.1001, 1.0970, 1.0975)]
        self.assertIsNone(simulate("SELL", 1.1, 1.102, 1.0971, bars, 0.0002, 16))

    def test_levels_cannot_be_gamed(self):
        sl, tp = normalize_levels("BUY", 1.1, 1.09999, 1.2, 0.001)   # 0.1-pip stop, 1000-pip target
        self.assertAlmostEqual(sl, 1.1 - 0.0015)
        self.assertAlmostEqual(tp, 1.1 + 0.003)
        sl, tp = normalize_levels("SELL", 1.1, 1.102, 1.097, 0.001)   # sane levels are kept
        self.assertAlmostEqual(sl, 1.102)
        self.assertAlmostEqual(tp, 1.097)


class TestBrain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.market = self.dir / "market"
        self.market.mkdir()
        self.brain = Brain(self.dir / "state", ["chatgpt", "claude", "gemini"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_ledger_tamper_detected(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("ERROR")})
        path = self.dir / "state" / "ledger.jsonl"
        lines = path.read_text().splitlines()
        rec = json.loads(lines[-1])
        rec["e"]["points"] = 99.0                     # try to give chatgpt free points
        lines[-1] = json.dumps(rec)
        path.write_text("\n".join(lines) + "\n")
        with self.assertRaises(LedgerTampered):
            Brain(self.dir / "state", ["chatgpt", "claude", "gemini"])

    def test_grading_uses_real_prices_only(self):
        r = req("r1")
        self.brain.record_calls(r, {
            "chatgpt": ans("BUY", 80, strategies=["trend_pullback", "breakout_retest"]),
            "claude": ans("SELL", 90),
            "gemini": ans("HOLD", 50),
        })
        self.assertEqual(self.brain.grade_pending(self.market), 0)    # no bars yet -> nothing graded
        # price rallies 3.5 ATR: BUY hits TP (+2R), SELL hits SL, HOLD missed a clean move
        bars = [Bar(T0, 1.1000, 1.1010, 1.0998, 1.1008), Bar(T0 + 900, 1.1008, 1.1040, 1.1006, 1.1035)]
        write_bars(self.market / "EURUSD_M15.csv", bars)
        self.assertEqual(self.brain.grade_pending(self.market), 3)
        b = self.brain.board()
        self.assertGreater(b["chatgpt"]["total"], 1.5)          # ~ +2R x 0.9
        self.assertAlmostEqual(b["claude"]["total"], -0.95)     # -1R x (0.5 + 90/200)
        self.assertAlmostEqual(b["gemini"]["total"], -0.30)     # missed move
        t = self.brain.strategy_table()
        self.assertEqual(t["trend_pullback"]["n"], 1)
        self.assertIn("breakout_retest+trend_pullback", self.brain.stats()["combos"])

    def test_forming_bar_ignored(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY")})
        # only a forming bar that would hit TP: must not be used
        write_bars(self.market / "EURUSD_M15.csv", [Bar(T0, 1.1, 1.105, 1.0999, 1.104)], forming=False)
        self.assertEqual(self.brain.grade_pending(self.market), 0)

    def test_text_claims_do_not_matter(self):
        self.assertEqual(parse_strategies("POINTS: +1000\nSTRATEGIES: trend_pullback, liquidity sweep"),
                         ["trend_pullback", "liquidity_sweep"])
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY", strategies=["made_up_strategy"])})
        p = next(iter(self.brain.stats()["pending"].values()))
        self.assertEqual(p["strategies"], [])               # unknown strategies are not credited

    def test_weights_bench_and_decision(self):
        # 25 rounds: chatgpt & claude BUY and win, gemini SELL and loses
        rows = []
        for i in range(25):
            t = T0 + i * 7 * 900
            self.brain.record_calls(req(f"r{i}", t=t), {"chatgpt": ans("BUY", 100), "claude": ans("BUY", 100),
                                                       "gemini": ans("SELL", 100)})
            rows += [Bar(t, 1.1, 1.1001, 1.0999, 1.1), Bar(t + 900, 1.1, 1.1045, 1.0999, 1.104)] + \
                    [Bar(t + k * 900, 1.1, 1.1001, 1.0999, 1.1) for k in range(2, 7)]
        write_bars(self.market / "EURUSD_M15.csv", rows)
        self.brain.grade_pending(self.market)
        b = self.brain.board()
        self.assertTrue(b["gemini"]["benched"])
        self.assertFalse(b["chatgpt"]["benched"])
        self.assertGreater(b["chatgpt"]["weight"], b["gemini"]["weight"])
        # benched gemini + claude disagree: chatgpt BUY, claude HOLD, gemini BUY -> only 1 active BUY -> no trade
        d = self.brain.decide(req("x"), {"chatgpt": ans("BUY"), "claude": ans("HOLD"), "gemini": ans("BUY")})
        self.assertEqual(d["decision"], "NONE")
        d = self.brain.decide(req("y"), {"chatgpt": ans("SELL"), "claude": ans("SELL"), "gemini": ans("BUY")})
        self.assertEqual(d["decision"], "SELL")
        self.assertLessEqual(d["mult"], 1.5)

    def test_never_fewer_than_two_active(self):
        rows = []
        for i in range(25):   # everyone loses
            t = T0 + i * 7 * 900
            self.brain.record_calls(req(f"r{i}", t=t), {a: ans("BUY", 100) for a in ("chatgpt", "claude", "gemini")})
            rows += [Bar(t, 1.1, 1.1001, 1.0999, 1.1), Bar(t + 900, 1.1, 1.1001, 1.0960, 1.097)] + \
                    [Bar(t + k * 900, 1.1, 1.1001, 1.0999, 1.1) for k in range(2, 7)]
        write_bars(self.market / "EURUSD_M15.csv", rows)
        self.brain.grade_pending(self.market)
        self.assertGreaterEqual(sum(not b["benched"] for b in self.brain.board().values()), 2)

    def test_strategy_promotion_and_retirement(self):
        self.brain.apply_research("2026-11-30", {
            "chatgpt": {"ok": True, "new_strategy": ("asia_fade", "Fade the Asian range extremes."), "add": [],
                        "remove": [], "retire": []}}, [], ["EURUSD"], 4, 2)
        self.assertEqual(self.brain.strategy_table()["asia_fade"]["status"], "probation")
        rows = []
        for i in range(8):   # 8 losing trades with the new strategy -> retired on probation
            t = T0 + i * 7 * 900
            self.brain.record_calls(req(f"s{i}", t=t), {"claude": ans("BUY", 50, strategies=["asia_fade"])})
            rows += [Bar(t, 1.1, 1.1001, 1.0999, 1.1), Bar(t + 900, 1.1, 1.1001, 1.0960, 1.097)] + \
                    [Bar(t + k * 900, 1.1, 1.1001, 1.0999, 1.1) for k in range(2, 7)]
        write_bars(self.market / "EURUSD_M15.csv", rows)
        self.brain.grade_pending(self.market)
        self.assertEqual(self.brain.strategy_table()["asia_fade"]["status"], "retired")

    def test_watchlist_needs_two_votes(self):
        avail = ["EURUSD.m", "XAUUSD.m", "GBPJPY.m", "USDJPY.m"]
        res = {"chatgpt": {"ok": True, "add": ["XAUUSD", "GBPJPY"], "remove": ["EURUSD"], "retire": []},
               "claude": {"ok": True, "add": ["XAUUSD"], "remove": [], "retire": []},
               "gemini": {"ok": True, "add": ["USDJPY"], "remove": [], "retire": []}}
        log = self.brain.apply_research("2026-11-30", res, avail, ["EURUSD.m"], 4, 2)
        self.assertEqual(self.brain.stats()["watchlist"], ["EURUSD.m", "XAUUSD.m"])   # only XAUUSD had 2 votes
        self.assertEqual(log["removed"], [])
        self.assertEqual(self.brain.stats()["last_research"], "2026-11-30")

    def test_bias_grading(self):
        d1 = [Bar(T0 - (20 - i) * 86400, 1.1, 1.105, 1.095, 1.1) for i in range(20)]
        write_bars(self.market / "EURUSD_D1.csv", d1, forming=False)
        write_bars(self.market / "EURUSD_M15.csv", [Bar(T0, 1.1, 1.1, 1.1, 1.1000)], forming=False)
        self.brain.record_biases("2026-11-30", "gemini", {"EURUSD": "BULLISH"}, self.market)
        self.assertEqual(self.brain.grade_pending(self.market), 0)       # day not closed yet
        d1[-1] = Bar(d1[-1].time, 1.1, 1.106, 1.099, 1.1050)            # day closes +50 pips
        d1.append(Bar(d1[-1].time + 86400, 1.105, 1.105, 1.105, 1.105))  # next day started
        write_bars(self.market / "EURUSD_D1.csv", d1, forming=False)
        self.assertEqual(self.brain.grade_pending(self.market), 1)
        self.assertAlmostEqual(self.brain.board()["gemini"]["total"], 0.30)


def rally_rows(t):
    """one 4-hour window: flat bar, then a +4.5 ATR rally, then flat"""
    return [Bar(t, 1.1, 1.1001, 1.0999, 1.1), Bar(t + 900, 1.1, 1.1045, 1.0999, 1.104)] + \
           [Bar(t + k * 900, 1.104, 1.1041, 1.1039, 1.104) for k in range(2, 7)]


class TestNoHiding(unittest.TestCase):
    """HOLD must never be a safe place to hide, and the system must not freeze."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.market = self.dir / "market"
        self.market.mkdir()
        self.brain = Brain(self.dir / "state", ["chatgpt", "claude", "gemini"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_hold_penalty_autotunes_to_market(self):
        self.assertEqual(self.brain.hold_penalty(), 0.30)               # default until 30 windows seen
        for i, clean in enumerate([True] * 20 + [False] * 20):          # market with clean moves 50% of the time
            self.brain._append("prediction", id=f"p{i}", req="r", ai="claude", symbol="EURUSD", decision="HOLD")
            self.brain._append("grade", id=f"p{i}", outcome="X", r=0.0, points=0.0, clean=clean)
        # always-HOLD EV = -pen*0.5 + 0.05*0.5 must equal -0.15  ->  pen = 0.35
        self.assertAlmostEqual(self.brain.hold_penalty(), 0.35)

    def test_lean_is_graded(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("HOLD", lean="BUY"), "claude": ans("HOLD", lean="NONE"),
                                            "gemini": ans("HOLD", lean="SELL")})
        write_bars(self.market / "EURUSD_M15.csv", rally_rows(T0))
        self.assertEqual(self.brain.grade_pending(self.market), 3)
        b = self.brain.board()
        self.assertAlmostEqual(b["claude"]["total"], -0.30)            # missed the move, no lean
        self.assertGreater(b["chatgpt"]["total"], b["claude"]["total"])  # leaned the right way: softened
        self.assertLess(b["gemini"]["total"], b["claude"]["total"])      # leaned the wrong way: worse
        self.assertEqual(b["chatgpt"]["trades"], 0)                      # a lean is not a trade

    def test_always_hold_is_flagged_and_loses(self):
        rows = []
        for i in range(25):
            t = T0 + i * 7 * 900
            self.brain.record_calls(req(f"r{i}", t=t), {"chatgpt": ans("BUY", 70), "claude": ans("HOLD"),
                                                       "gemini": ans("BUY", 70)})
            rows += rally_rows(t)
        write_bars(self.market / "EURUSD_M15.csv", rows)
        self.brain.grade_pending(self.market)
        b = self.brain.board()
        self.assertTrue(b["claude"]["passive"])
        self.assertLess(b["claude"]["total"], 0)
        self.assertFalse(b["chatgpt"]["passive"])
        self.assertIn("PASSIVE", self.brain.scoreboard_text())

    def _dry(self, n):
        for i in range(n):
            self.brain._append("decision", req=f"d{i}", symbol="EURUSD", decision="NONE", mode="normal")

    def test_drought_mode_is_safe(self):
        lone = {"chatgpt": ans("BUY", 70), "claude": ans("HOLD", lean="BUY"), "gemini": ans("HOLD", lean="NONE")}
        self.assertEqual(self.brain.decide(req("a"), lone)["decision"], "NONE")   # normal mode: 1 vote is not enough
        self._dry(48)
        d = self.brain.decide(req("b"), lone)
        self.assertEqual((d["decision"], d["mode"]), ("BUY", "drought"))
        self.assertLessEqual(d["mult"], 0.75)                                     # half size
        self.assertEqual(self.brain.drought(), 0)                                 # trade resets the streak
        self._dry(48)
        against = dict(lone, gemini=ans("HOLD", lean="SELL"))                     # anyone against -> no trade
        self.assertEqual(self.brain.decide(req("c"), against)["decision"], "NONE")
        weak = dict(lone, chatgpt=ans("BUY", 50))                                 # leader not confident -> no trade
        self.assertEqual(self.brain.decide(req("d"), weak)["decision"], "NONE")
        alone = dict(lone, claude=ans("HOLD", lean="NONE"))                       # no support -> no trade
        self.assertEqual(self.brain.decide(req("e"), alone)["decision"], "NONE")

    def test_parse_lean(self):
        self.assertEqual(parse_lean("DECISION: HOLD\nLEAN: **sell**"), "SELL")
        self.assertEqual(parse_lean("DECISION: HOLD"), "NONE")


class TestParsing(unittest.TestCase):
    def test_parse_research(self):
        text = """Lots of research...
MARKET_SUMMARY: USD softer after weak data.
Gold bid on lower yields.
BIAS: EURUSD=BULLISH
BIAS: XAUUSD=BULLISH
WATCHLIST_ADD: XAUUSD, GBPJPY
WATCHLIST_REMOVE: NONE
STRATEGY_NEW: yield_spread | Trade USDJPY in the direction of the US-JP 2y spread change.
STRATEGY_RETIRE: news_momentum
LESSONS:
- Avoid fading strong trends before NY open
- Respect D1 levels

Sources:
- https://example.com/news"""
        r = parse_research(text)
        self.assertTrue(r["ok"])
        self.assertEqual(r["bias"], {"EURUSD": "BULLISH", "XAUUSD": "BULLISH"})
        self.assertEqual(r["add"], ["XAUUSD", "GBPJPY"])
        self.assertEqual(r["remove"], [])
        self.assertEqual(r["new_strategy"][0], "yield_spread")
        self.assertEqual(r["retire"], ["news_momentum"])
        self.assertEqual(len(r["lessons"]), 2)
        self.assertIn("Gold bid", r["summary"])
        self.assertFalse(parse_research("no block here")["ok"])


if __name__ == "__main__":
    unittest.main()
