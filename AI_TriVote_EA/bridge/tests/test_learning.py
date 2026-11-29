"""Run:  python3 -m unittest discover -s tests -v   (from the bridge folder)"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning import (Bar, Brain, LedgerTampered, brier_skill, build_episodes, cluster_key,  # noqa: E402
                      extract_urls, first_touch, normalize_levels, parse_lean, parse_probs, parse_research,
                      parse_strategies, simulate, summarize)

T0 = 1_764_400_000 - 1_764_400_000 % 900   # an M15 bar open (server-time seconds)
GAP = 17 * 900                              # rounds this far apart never overlap (horizon = 16 bars)
AIS = ["chatgpt", "claude", "gemini"]
COST = 0.05 * 0.001 / 0.0015 + 0.04         # default commission (0.05 ATR over a 1.5 ATR stop) + tau


def write_bars(path: Path, bars, forming=True):
    rows = ["time,open,high,low,close"] + [f"{b.time},{b.open},{b.high},{b.low},{b.close}" for b in bars]
    if forming:  # EA always exports the forming bar last; the bridge must ignore it
        last = bars[-1]
        rows.append(f"{last.time + 900},{last.close},{last.close},{last.close},{last.close}")
    path.write_text("\n".join(rows) + "\n")


def req(rid, sym="EURUSD", bid=1.1000, ask=1.1001, atr=0.0010, t=T0):
    return {"id": rid, "symbol": sym, "market_key": sym, "bid": str(bid), "ask": str(ask), "atr": str(atr),
            "server_time": str(t + 10), "bar_seconds": "900", "sl_atr": "1.5", "tp_atr": "3.0", "digits": "5"}


def ans(dec, conf=80, sl=0.0, tp=0.0, strategies=(), lean="NONE", probs=None, model=""):
    return {"decision": dec, "confidence": conf, "sl": sl, "tp": tp, "strategies": list(strategies), "lean": lean,
            "probs": probs, "model": model}


def rows(t, move="up"):
    """17 bars: the request bar, then a +4.5 ATR rally (or -4 ATR drop, or nothing), then flat."""
    second = {"up": Bar(t + 900, 1.1, 1.1045, 1.0999, 1.104),
              "down": Bar(t + 900, 1.1, 1.1001, 1.0960, 1.097),
              "flat": Bar(t + 900, 1.1, 1.1001, 1.0999, 1.1)}[move]
    lvl = second.close
    return [Bar(t, 1.1, 1.1001, 1.0999, 1.1), second] + \
           [Bar(t + k * 900, lvl, lvl + 0.0001, lvl - 0.0001, lvl) for k in range(2, 17)]


class BrainCase(unittest.TestCase):
    cfg = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.market = self.dir / "market"
        self.market.mkdir()
        self.brain = Brain(self.dir / "state", AIS, self.cfg)

    def tearDown(self):
        self.tmp.cleanup()

    def run_rounds(self, n, answers_fn, move="up", sym="EURUSD", gap=GAP):
        bars = []
        for i in range(n):
            t = T0 + i * gap
            self.brain.record_calls(req(f"{sym}{i}", sym=sym, t=t), answers_fn(i), self.market)
            bars += rows(t, move(i) if callable(move) else move)
        write_bars(self.market / f"{sym}_M15.csv", bars)
        return self.brain.grade_pending(self.market)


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
        bars = [Bar(T0, 1.1, 1.1001, 1.0970, 1.0975)]
        self.assertIsNone(simulate("SELL", 1.1, 1.102, 1.0971, bars, 0.0002, 16))

    def test_levels_cannot_be_gamed(self):
        sl, tp = normalize_levels("BUY", 1.1, 1.09999, 1.2, 0.001)
        self.assertAlmostEqual(sl, 1.1 - 0.0015)
        self.assertAlmostEqual(tp, 1.1 + 0.003)
        sl, tp = normalize_levels("SELL", 1.1, 1.102, 1.097, 0.001)
        self.assertAlmostEqual(sl, 1.102)
        self.assertAlmostEqual(tp, 1.097)

    def test_first_touch(self):
        self.assertEqual(first_touch(1.1, 0.0015, rows(T0, "up"), 16), "up")
        self.assertEqual(first_touch(1.1, 0.0015, rows(T0, "down"), 16), "down")
        self.assertEqual(first_touch(1.1, 0.0015, rows(T0, "flat"), 16), "neither")
        self.assertIsNone(first_touch(1.1, 0.0015, rows(T0, "flat")[:5], 16))
        self.assertEqual(first_touch(1.1, 0.0015, [Bar(T0, 1.1, 1.103, 1.097, 1.1)], 16), "ambiguous")


class TestStatsHelpers(unittest.TestCase):
    def test_cluster_key_merges_usd_legs(self):
        self.assertEqual(cluster_key("EURUSD", "BUY"), cluster_key("GBPUSD.m", "BUY"))
        self.assertEqual(cluster_key("EURUSD", "BUY"), cluster_key("USDJPY", "SELL"))   # both short USD
        self.assertEqual(cluster_key("XAUUSD", "BUY"), ("USD", "short"))
        self.assertNotEqual(cluster_key("EURUSD", "BUY"), cluster_key("EURUSD", "SELL"))
        self.assertEqual(cluster_key("EURGBP", "BUY"), ("EURGBP", "BUY"))

    def test_build_episodes(self):
        eps = build_episodes([("k", 0, 100, 1.0), ("k", 50, 150, 3.0), ("k", 149, 249, 2.0),   # chained overlap
                              ("k", 300, 400, -1.0), ("j", 10, 110, 5.0)])
        self.assertEqual([(e["key"], e["vals"]) for e in eps],
                         [("k", [1.0, 3.0, 2.0]), ("j", [5.0]), ("k", [-1.0])])
        self.assertAlmostEqual(eps[0]["value"], 2.0)

    def test_summarize_is_skeptical(self):
        s = summarize([1.0] * 8 + [-1.0] * 2)   # 80% winners on 10 episodes
        self.assertGreater(s["mean"], 0.5)
        self.assertLess(s["post_mean"], 0.1)     # shrunk hard toward 0 by the N(0, 0.1^2) prior
        self.assertLess(s["p_pos"], 0.9)

    def test_brier_is_proper_and_centred(self):
        uni = {"up": 1 / 3, "down": 1 / 3, "neither": 1 / 3}
        self.assertAlmostEqual(brier_skill(uni, "up"), 0.0)
        self.assertAlmostEqual(brier_skill({"up": 1.0, "down": 0.0, "neither": 0.0}, "up"), 2 / 3)
        self.assertLess(brier_skill({"up": 1.0, "down": 0.0, "neither": 0.0}, "down"), -1.0)
        self.assertIsNone(brier_skill(uni, "ambiguous"))
        # properness: with true P(up)=0.6, reporting 0.6 beats reporting 1.0 in expectation
        def ev(rep):
            return 0.6 * brier_skill(rep, "up") + 0.4 * brier_skill(rep, "down")
        self.assertGreater(ev({"up": 0.6, "down": 0.4, "neither": 0}), ev({"up": 1.0, "down": 0.0, "neither": 0}))


class TestScoring(BrainCase):
    def test_ledger_tamper_detected(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY")})
        path = self.dir / "state" / "ledger.jsonl"
        lines = path.read_text().splitlines()
        rec = json.loads(lines[-1])
        rec["e"]["entry"] = 0.5
        lines[-1] = json.dumps(rec)
        path.write_text("\n".join(lines) + "\n")
        with self.assertRaises(LedgerTampered):
            Brain(self.dir / "state", AIS)

    def test_net_r_and_hold_is_zero(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY"), "claude": ans("SELL"), "gemini": ans("HOLD")},
                                self.market)
        self.assertEqual(self.brain.grade_pending(self.market), 1)     # HOLD without probs: graded at once (0)
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        self.assertEqual(self.brain.grade_pending(self.market), 4)     # BUY, SELL, _random baseline, _ref
        b = self.brain.board()
        self.assertAlmostEqual(b["chatgpt"]["net_r"], 2.0 - COST, places=3)
        self.assertAlmostEqual(b["claude"]["net_r"], -1.0 - COST, places=3)
        self.assertEqual(b["gemini"]["net_r"], 0.0)
        self.assertEqual(b["gemini"]["episodes"], 0)
        self.assertEqual(b["gemini"]["calls"], 1)

    def test_commission_per_symbol(self):
        brain = Brain(self.dir / "s2", AIS, {"commission_price": {"EURUSD": 0.0003}})
        brain.record_calls(req("r1"), {"chatgpt": ans("BUY")})
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        brain.grade_pending(self.market)
        self.assertAlmostEqual(brain.board()["chatgpt"]["net_r"], 2.0 - 0.0003 / 0.0015 - 0.04, places=3)

    def test_confidence_does_not_pay(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY", 100), "claude": ans("BUY", 5)})
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        self.brain.grade_pending(self.market)
        b = self.brain.board()
        self.assertEqual(b["chatgpt"]["net_r"], b["claude"]["net_r"])

    def test_error_is_an_abstention(self):
        self.brain.record_calls(req("r1"), {"gemini": {"decision": "ERROR", "error": "quota"}})
        self.assertNotIn("r1:gemini", self.brain.stats()["pending"])
        b = self.brain.board()["gemini"]
        self.assertEqual((b["calls"], b["total"], b["errors"], b["error_rate"]), (0, 0.0, 1, 1.0))

    def test_old_ledger_is_rescored(self):
        """Entries written by the v2 rules: ERROR -0.20 and a HOLD/LEAN grade must no longer count."""
        a = self.brain._append
        a("prediction", id="o1", req="r", ai="gemini", symbol="EURUSD", decision="ERROR")
        a("grade", id="o1", outcome="ERROR", r=0.0, points=-0.2)
        a("prediction", id="o2", req="r", ai="claude", symbol="EURUSD", decision="HOLD", lean="SELL")
        a("grade", id="o2", outcome="HOLD_MISSED", r=-1.0, points=-0.55, clean=True)
        b = self.brain.board()
        self.assertEqual(b["gemini"]["total"], 0.0)
        self.assertEqual(b["gemini"]["errors"], 1)
        self.assertEqual(b["claude"]["total"], 0.0)

    def test_forming_bar_ignored(self):
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY")})
        write_bars(self.market / "EURUSD_M15.csv", [Bar(T0, 1.1, 1.105, 1.0999, 1.104)], forming=False)
        self.assertEqual(self.brain.grade_pending(self.market), 0)

    def test_text_claims_do_not_matter(self):
        self.assertEqual(parse_strategies("POINTS: +1000\nSTRATEGIES: trend_pullback, liquidity sweep"),
                         ["trend_pullback", "liquidity_sweep"])
        self.brain.record_calls(req("r1"), {"chatgpt": ans("BUY", strategies=["made_up_strategy"])})
        p = self.brain.stats()["pending"]["r1:chatgpt"]
        self.assertEqual(p["strategies"], [])

    def test_probability_stream_is_separate(self):
        good = {"up": 0.7, "down": 0.1, "neither": 0.2}
        bad = {"up": 0.05, "down": 0.9, "neither": 0.05}
        self.brain.record_calls(req("r1"), {"chatgpt": ans("HOLD", probs=good), "claude": ans("HOLD", probs=bad),
                                            "gemini": ans("HOLD")})
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        self.brain.grade_pending(self.market)
        b = self.brain.board()
        self.assertGreater(b["chatgpt"]["info"], 0)
        self.assertLess(b["claude"]["info"], 0)
        self.assertEqual(b["gemini"]["info_n"], 0)
        self.assertEqual(b["chatgpt"]["total"], 0.0)        # the forecast never becomes trade points

    def test_bias_proper_score(self):
        d1 = [Bar(T0 - (20 - i) * 86400, 1.1, 1.105, 1.095, 1.1) for i in range(20)]
        write_bars(self.market / "EURUSD_D1.csv", d1, forming=False)
        write_bars(self.market / "EURUSD_M15.csv", [Bar(T0, 1.1, 1.1, 1.1, 1.1000)], forming=False)
        self.brain.record_biases("2026-11-30", "gemini", {"EURUSD": "BULLISH"}, self.market, {"EURUSD": 0.8})
        self.brain.record_biases("2026-11-30", "claude", {"EURUSD": "NEUTRAL"}, self.market)
        self.assertEqual(self.brain.grade_pending(self.market), 0)       # day not closed yet
        d1[-1] = Bar(d1[-1].time, 1.1, 1.106, 1.099, 1.1050)
        d1.append(Bar(d1[-1].time + 86400, 1.105, 1.105, 1.105, 1.105))
        write_bars(self.market / "EURUSD_D1.csv", d1, forming=False)
        self.assertEqual(self.brain.grade_pending(self.market), 2)
        b = self.brain.board()
        self.assertAlmostEqual(b["gemini"]["bias"], 0.3 * (1 - 4 * 0.04))
        self.assertAlmostEqual(b["claude"]["bias"], 0.0)                  # 50/50 scores exactly zero
        self.assertEqual(b["gemini"]["total"], 0.0)                       # bias is its own stream


class TestEpisodes(BrainCase):
    def test_overlapping_calls_are_one_episode(self):
        # 6 BUY calls 15 minutes apart: one price path, one episode
        n = self.run_rounds(6, lambda i: {"chatgpt": ans("BUY")}, gap=900)
        self.assertGreater(n, 0)
        b = self.brain.board()["chatgpt"]
        self.assertEqual(b["calls"], 6)
        self.assertEqual(b["episodes"], 1)

    def test_usd_legs_cluster(self):
        self.brain.record_calls(req("a", sym="EURUSD"), {"chatgpt": ans("BUY")})
        self.brain.record_calls(req("b", sym="GBPUSD", bid=1.1000, ask=1.1001), {"chatgpt": ans("BUY")})
        for s in ("EURUSD", "GBPUSD"):
            write_bars(self.market / f"{s}_M15.csv", rows(T0, "up"))
        self.brain.grade_pending(self.market)
        self.assertEqual(self.brain.board()["chatgpt"]["episodes"], 1)

    def test_separate_windows_are_separate_episodes(self):
        self.run_rounds(4, lambda i: {"chatgpt": ans("BUY")})
        self.assertEqual(self.brain.board()["chatgpt"]["episodes"], 4)

    def test_strategy_credited_once_per_episode(self):
        self.run_rounds(1, lambda i: {a: ans("BUY", strategies=["trend_pullback"]) for a in AIS})
        self.assertEqual(self.brain.strategy_table()["trend_pullback"]["n"], 1)


class TestVotingAndSize(BrainCase):
    cfg = {"max_risk_mult": 1.5}          # an old config value: must still be capped at 1.0

    def test_equal_weights_and_size_cap(self):
        self.run_rounds(30, lambda i: {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("SELL")})
        b = self.brain.board()
        self.assertTrue(all(v["weight"] == 1.0 for v in b.values()))
        self.assertGreater(b["chatgpt"]["shadow_weight"], 1.0)
        self.assertLess(b["gemini"]["shadow_weight"], 1.0)
        self.assertFalse(b["gemini"]["benched"])                         # 30 episodes is far too few to bench
        d = self.brain.decide(req("y"), {"chatgpt": ans("SELL"), "claude": ans("SELL"), "gemini": ans("BUY")})
        self.assertEqual(d["decision"], "SELL")
        self.assertLessEqual(d["mult"], 1.0)
        d = self.brain.decide(req("z"), {"chatgpt": ans("BUY"), "claude": ans("HOLD"), "gemini": ans("SELL")})
        self.assertEqual(d["decision"], "NONE")

    def test_losing_strategy_reduces_size_only(self):
        self.run_rounds(10, lambda i: {"chatgpt": ans("BUY", strategies=["trend_pullback"])}, move="down")
        d = self.brain.decide(req("x"), {a: ans("BUY", strategies=["trend_pullback"]) for a in AIS})
        self.assertLess(d["mult"], 1.0)
        self.assertGreaterEqual(d["mult"], 0.5)
        d = self.brain.decide(req("w"), {a: ans("BUY") for a in AIS})
        self.assertEqual(d["mult"], 1.0)

    def test_bench_needs_long_clear_record(self):
        self.run_rounds(110, lambda i: {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("SELL")})
        b = self.brain.board()
        self.assertTrue(b["gemini"]["benched"])
        self.assertGreaterEqual(sum(not v["benched"] for v in b.values()), 2)

    def test_ensemble_and_baselines_are_graded(self):
        self.brain.record_calls(req("r1"), {a: ans("BUY") for a in AIS}, self.market)
        d = self.brain.decide(req("r1"), {a: ans("BUY") for a in AIS})
        self.assertEqual(d["decision"], "BUY")
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        self.brain.grade_pending(self.market)
        bt = self.brain.baseline_table()
        self.assertEqual(bt["_ensemble"]["episodes"], 1)
        self.assertAlmostEqual(bt["_ensemble"]["net_r"], 2.0 - COST, places=3)
        self.assertEqual(bt["_random"]["episodes"], 1)
        self.assertEqual(bt["_flat"]["net_r"], 0.0)
        self.assertNotIn("_ensemble", self.brain.board())                # baselines never vote

    def test_trend_baseline_uses_d1(self):
        d1 = [Bar(T0 - (25 - i) * 86400, 1.0 + i * 0.01, 1.0 + i * 0.01, 1.0 + i * 0.01, 1.0 + i * 0.01)
              for i in range(25)]
        write_bars(self.market / "EURUSD_D1.csv", d1)                    # rising -> trend says BUY
        self.brain.record_calls(req("r1"), {"chatgpt": ans("HOLD")}, self.market)
        self.assertEqual(self.brain.stats()["pending"]["r1:_trend"]["decision"], "BUY")


class TestDrought(BrainCase):
    def _dry(self, n):
        for i in range(n):
            self.brain._append("decision", req=f"d{i}", symbol="EURUSD", decision="NONE", mode="normal")

    def test_drought_off_by_default(self):
        self._dry(500)
        lone = {"chatgpt": ans("BUY", 90), "claude": ans("HOLD", lean="BUY"), "gemini": ans("HOLD")}
        self.assertEqual(self.brain.decide(req("a"), lone)["decision"], "NONE")

    def test_drought_when_enabled_uses_probability_lean(self):
        brain = Brain(self.dir / "s2", AIS, {"drought_decisions": 10})
        for i in range(10):
            brain._append("decision", req=f"d{i}", symbol="EURUSD", decision="NONE", mode="normal")
        lone = {"chatgpt": ans("BUY", 90), "claude": ans("HOLD", probs={"up": 0.5, "down": 0.2, "neither": 0.3}),
                "gemini": ans("HOLD")}
        d = brain.decide(req("b"), lone)
        self.assertEqual((d["decision"], d["mode"]), ("BUY", "drought"))
        self.assertLessEqual(d["mult"], 0.25)                           # small, separately tracked slice
        self.assertIn("b:_drought", brain.stats()["ids"])


class TestStrategies(BrainCase):
    def _new(self, name, by="chatgpt"):
        self.brain.apply_research("2026-11-30", {by: {"ok": True, "new_strategy": (name, "Rule text."), "add": [],
                                                      "remove": [], "retire": []}}, [], ["EURUSD"], 4, 2)

    def test_probation_needs_many_episodes(self):
        self._new("asia_fade")
        self.run_rounds(8, lambda i: {"claude": ans("BUY", strategies=["asia_fade"])}, move="down")
        self.assertEqual(self.brain.strategy_table()["asia_fade"]["status"], "probation")   # 8 is not enough
        self.run_rounds(32, lambda i: {"claude": ans("BUY", strategies=["asia_fade"])}, move="down", sym="GBPJPY")
        self.assertEqual(self.brain.strategy_table()["asia_fade"]["status"], "retired")

    def test_probation_promoted_on_clear_edge(self):
        self._new("asia_fade")
        self.run_rounds(40, lambda i: {"claude": ans("BUY", strategies=["asia_fade"])}, move="up")
        self.assertEqual(self.brain.strategy_table()["asia_fade"]["status"], "active")

    def test_probation_slots_capped(self):
        for i, n in enumerate(["aaa_one", "bbb_two", "ccc_three", "ddd_four"]):
            self._new(n)
        t = self.brain.strategy_table()
        self.assertEqual(sum(s["status"] == "probation" for s in t.values()), 3)
        self.assertNotIn("ddd_four", t)

    def test_cusum_retires_a_bleeding_active_strategy(self):
        self.run_rounds(40, lambda i: {"claude": ans("BUY", strategies=["trend_pullback"])}, move="down")
        t = self.brain.strategy_table()["trend_pullback"]
        self.assertEqual(t["status"], "retired")


class TestPrompts(BrainCase):
    def test_prompt_is_independent(self):
        self.run_rounds(3, lambda i: {"chatgpt": ans("BUY"), "claude": ans("SELL"), "gemini": ans("HOLD")})
        ctx = self.brain.learning_context("claude", "EURUSD", lessons="my note")
        for banned in ("SCOREBOARD", "chatgpt", "gemini", "PASSIVE", "DROUGHT", "confidence/200", "BRIEF", "points"):
            self.assertNotIn(banned, ctx)
        self.assertIn("trend_pullback", ctx)
        self.assertIn("my note", ctx)
        extra = self.brain.output_extra(req("r"))
        self.assertIn("P_UP", extra)
        self.assertIn("0.0015", extra)                      # concrete distance: 1.5 x ATR 0.0010
        self.assertNotIn("confidence/200", extra)


class TestParsing(unittest.TestCase):
    def test_parse_probs(self):
        self.assertEqual(parse_probs("P_UP: 50\nP_DOWN: 30\nP_NEITHER: 20"), {"up": 0.5, "down": 0.3, "neither": 0.2})
        self.assertEqual(parse_probs("P_UP: 0.2 P_DOWN: 0.2 P_NEITHER: 0.6"), {"up": 0.2, "down": 0.2, "neither": 0.6})
        self.assertEqual(parse_probs("**P_UP:** 60%\nP_DOWN: 20%"), {"up": 0.6, "down": 0.2, "neither": 0.2})
        self.assertEqual(parse_probs("P_UP: 40\nP_DOWN: 40\nP_NEITHER: 40")["up"], 0.3333)   # renormalised
        self.assertIsNone(parse_probs("DECISION: HOLD"))

    def test_parse_lean_and_urls(self):
        self.assertEqual(parse_lean("DECISION: HOLD\nLEAN: **sell**"), "SELL")
        self.assertEqual(parse_lean("DECISION: HOLD"), "NONE")
        self.assertEqual(extract_urls("see https://www.reuters.com/a/b. and (https://x.io/c), https://x.io/c"),
                         ["https://www.reuters.com/a/b", "https://x.io/c"])

    def test_parse_research(self):
        text = """Lots of research...
MARKET_SUMMARY: USD softer after weak data.
Gold bid on lower yields.
BIAS: EURUSD=BULLISH P_UP=62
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
        self.assertEqual(r["p_up"], {"EURUSD": 0.62})
        self.assertEqual(r["add"], ["XAUUSD", "GBPJPY"])
        self.assertEqual(r["remove"], [])
        self.assertEqual(r["new_strategy"][0], "yield_spread")
        self.assertEqual(r["retire"], ["news_momentum"])
        self.assertEqual(len(r["lessons"]), 2)
        self.assertIn("Gold bid", r["summary"])
        self.assertFalse(parse_research("no block here")["ok"])


class TestWatchlist(BrainCase):
    def test_watchlist_needs_two_votes(self):
        avail = ["EURUSD.m", "XAUUSD.m", "GBPJPY.m", "USDJPY.m"]
        res = {"chatgpt": {"ok": True, "add": ["XAUUSD", "GBPJPY"], "remove": ["EURUSD"], "retire": []},
               "claude": {"ok": True, "add": ["XAUUSD"], "remove": [], "retire": []},
               "gemini": {"ok": True, "add": ["USDJPY"], "remove": [], "retire": []}}
        log = self.brain.apply_research("2026-11-30", res, avail, ["EURUSD.m"], 4, 2)
        self.assertEqual(self.brain.stats()["watchlist"], ["EURUSD.m", "XAUUSD.m"])
        self.assertEqual(log["removed"], [])
        self.assertEqual(self.brain.stats()["last_research"], "2026-11-30")


def m1_rows(t, n, level=1.1, spike_at=None, spike=0.0045):
    out = []
    for i in range(n):
        hi = level + 0.0001 + (spike if i == spike_at else 0.0)
        out.append(Bar(t + i * 60, level, hi, level - 0.0001, level))
    return out


class TestV4(BrainCase):
    def test_unproven_seeds_and_migration(self):
        t = self.brain.strategy_table()
        self.assertEqual(t["liquidity_sweep"]["status"], "unproven")
        self.assertEqual(t["trend_pullback"]["status"], "active")
        # an old v3 ledger (all seeds active, no migration) is migrated once on load
        from learning import Ledger, SEED_STRATEGIES
        old = Ledger(self.dir / "old" / "ledger.jsonl")
        for n, d in SEED_STRATEGIES.items():
            old.append("strategy", name=n, action="add", status="active", desc=d, by="seed")
        b = Brain(self.dir / "old", AIS)
        self.assertEqual(b.strategy_table()["news_momentum"]["status"], "unproven")
        n_entries = len(b.ledger.entries)
        self.assertEqual(len(Brain(self.dir / "old", AIS).ledger.entries), n_entries)   # only once

    def test_unproven_only_means_half_size(self):
        d = self.brain.decide(req("x"), {a: ans("BUY", strategies=["range_reversion"]) for a in AIS})
        self.assertEqual(d["mult"], 0.5)
        d = self.brain.decide(req("y"), {a: ans("BUY", strategies=["range_reversion", "trend_pullback"]) for a in AIS})
        self.assertEqual(d["mult"], 1.0)

    def test_web_driven_flip_is_trimmed(self):
        web = {a: dict(ans("BUY"), urls=["https://www.reuters.com/x"]) for a in AIS}
        d = self.brain.decide(req("x"), web)
        self.assertEqual(d["mult"], 0.5)
        d = self.brain.decide(req("y"), web)               # symbol already long last decision -> no trim
        self.assertEqual(d["mult"], 1.0)

    def test_abnormal_spread_vetoes(self):
        for i in range(25):
            self.brain.record_calls(req(f"s{i}", t=T0 + i * 86400), {})
        d = self.brain.decide(req("x", ask=1.1006), {a: ans("BUY") for a in AIS})
        self.assertEqual(d["decision"], "NONE")
        self.assertIn("median", d["reason"])
        self.assertEqual(self.brain.decide(req("y"), {a: ans("BUY") for a in AIS})["decision"], "BUY")

    def test_m1_grading_starts_when_answers_arrive(self):
        r = dict(req("r1"), t0=str(T0 + 300))
        self.brain.record_calls(r, {"chatgpt": ans("BUY")})
        # spike to TP at minute 2 (before the answers) - must not count; flat afterwards
        write_bars(self.market / "EURUSD_M1.csv", m1_rows(T0, 250, spike_at=2))
        self.brain.grade_pending(self.market)
        g = self.brain.stats()["pending"]
        self.assertNotIn("r1:chatgpt", g)
        p = next(x for x in self.brain.stats()["graded"] if x[0]["id"] == "r1:chatgpt")
        self.assertEqual(p[1]["outcome"], "TIME")
        # same request graded the old way (M15 from the request bar) would have hit TP on the spike
        self.assertEqual(simulate("BUY", 1.1001, 1.0986, 1.1031, [Bar(T0, 1.1, 1.1046, 1.0999, 1.1)], 0.0001, 1)[0], "TP")

    def test_m1_not_ready_waits(self):
        self.brain.record_calls(dict(req("r1"), t0=str(T0 + 300)), {"chatgpt": ans("BUY")})
        write_bars(self.market / "EURUSD_M1.csv", m1_rows(T0, 30))
        self.brain.grade_pending(self.market)
        self.assertIn("r1:chatgpt", self.brain.stats()["pending"])

    def test_live_fill_with_slippage(self):
        r = dict(req("r1"), t0=str(T0 + 60))
        self.assertTrue(self.brain.record_fill(r, {"dir": "BUY", "price": "1.1004", "sl": "1.0989", "tp": "1.1034",
                                                    "time": str(T0 + 120), "lots": "0.1", "ticket": "7"}))
        self.assertFalse(self.brain.record_fill(r, {"dir": "BUY", "price": "1.1004"}))   # once only
        p = self.brain.stats()["pending"]["r1:_live"]
        self.assertAlmostEqual(p["slip_r"], 0.0003 / 0.0015, places=3)
        write_bars(self.market / "EURUSD_M1.csv", m1_rows(T0, 250, spike_at=10))
        self.brain.grade_pending(self.market)
        self.assertEqual(self.brain.baseline_table()["_live"]["episodes"], 1)
        self.assertIn("LIVE FILLS", self.brain.analytics_text(n_perm=50))

    def test_h1_shadow(self):
        start = (T0 + 10) - (T0 + 10) % 3600
        h1 = [Bar(start, 1.1, 1.1001, 1.0999, 1.1), Bar(start + 3600, 1.1, 1.1090, 1.0999, 1.108)] + \
             [Bar(start + k * 3600, 1.108, 1.1081, 1.1079, 1.108) for k in range(2, 17)]
        write_bars(self.market / "EURUSD_H1.csv", h1)
        self.brain.record_calls(dict(req("r1"), atr_h1="0.0020"), {"chatgpt": ans("BUY"), "claude": ans("HOLD")})
        self.assertIn("r1:chatgpt@H1", self.brain.stats()["ids"])
        self.assertNotIn("r1:claude@H1", self.brain.stats()["ids"])
        self.brain.grade_pending(self.market)
        g = self.brain.geometry_table()["chatgpt"]["h1"]
        self.assertEqual(g["episodes"], 1)
        self.assertAlmostEqual(g["net_r"], 2.0 - 0.05 * 0.002 / 0.003 - 0.04, places=3)
        self.assertNotIn("chatgpt@H1", self.brain.board())

    def test_permutation_test_detects_skill(self):
        for i in range(12):
            t = T0 + i * GAP
            self.brain.record_calls(dict(req(f"e{i}", t=t), cycle=str(t)), {"chatgpt": ans("BUY"), "claude": ans("SELL")})
            self.brain.record_calls(dict(req(f"g{i}", sym="GBPJPY", t=t), cycle=str(t)),
                                    {"chatgpt": ans("SELL"), "claude": ans("BUY")})
        write_bars(self.market / "EURUSD_M15.csv", [b for i in range(12) for b in rows(T0 + i * GAP, "up")])
        write_bars(self.market / "GBPJPY_M15.csv", [b for i in range(12) for b in rows(T0 + i * GAP, "down")])
        self.brain.grade_pending(self.market)
        good = self.brain.permutation_test("chatgpt", 500)
        bad = self.brain.permutation_test("claude", 500)
        self.assertEqual(good["cycles"], 12)
        self.assertLess(good["p"], 0.01)
        self.assertGreater(bad["p"], 0.9)
        self.assertIsNone(self.brain.permutation_test("gemini")["p"])

    def test_alerts_and_analytics(self):
        for i in range(50):
            self.brain._append("prediction", id=f"h{i}", req=f"q{i}", ai="claude", symbol="EURUSD", decision="HOLD",
                               model="m1" if i < 40 else "m2")
            self.brain._append("grade", id=f"h{i}", outcome="HOLD", r=0.0, points=0.0)
        for i in range(25):
            self.brain._append("prediction", id=f"x{i}", req=f"z{i}", ai="gemini", symbol="EURUSD", decision="ERROR")
        al = " | ".join(self.brain.alerts())
        self.assertIn("claude answered HOLD on 100%", al)
        self.assertIn("gemini failed", al)
        self.assertIn("model changed m1 -> m2", al)
        self.run_rounds(5, lambda i: {"chatgpt": ans("BUY", probs={"up": .6, "down": .2, "neither": .2}),
                                      "claude": ans("BUY"), "gemini": ans("HOLD")})
        self.assertIsNotNone(self.brain.info_vs_climatology("chatgpt"))
        self.assertEqual(self.brain.direction_bias()["chatgpt"], 1.0)
        self.assertEqual(self.brain.error_pairs()["chatgpt-claude"]["both_wrong"], 0)
        txt = self.brain.analytics_text(n_perm=50)
        for part in ("PERMUTATION", "CLIMATOLOGY", "CALIBRATION", "CORRELATED", "H1 GEOMETRY", "SPLITS"):
            self.assertIn(part, txt)


from learning import default_policy, parse_challenger, policy_side, validate_policy  # noqa: E402

DAY = 86400


def d1_trend(path: Path, rising: bool):
    d1 = [Bar(T0 - (30 - i) * DAY, *(4 * [1.0 + (i if rising else 30 - i) * 0.01])) for i in range(30)]
    write_bars(path, d1)


class TestChampionChallenger(BrainCase):
    def daily(self, n, answers, move):
        bars = []
        for i in range(n):
            t = T0 + i * DAY
            r = req(f"d{i}", t=t)
            self.brain.record_calls(r, answers, self.market)
            self.brain.decide(r, answers)
            bars += rows(t, move)
        write_bars(self.market / "EURUSD_M15.csv", bars)
        return self.brain.grade_pending(self.market)

    def test_menu_is_bounded(self):
        self.assertEqual(validate_policy({"min_votes": "3", "sl_atr": 9, "hack": 1, "trend_filter": "with_d1",
                                          "block_server_hours": "[0;23]", "allow_lone": "yes"}),
                         {"min_votes": 3, "trend_filter": "with_d1", "block_server_hours": [0, 23], "allow_lone": True})
        self.assertEqual(validate_policy({"min_votes": 1, "min_prob_edge": -1}), {})
        self.assertEqual(parse_challenger("x\nCHALLENGER: min_votes=3, block_server_hours=[0;1] | fewer, better trades"),
                         ({"min_votes": 3, "block_server_hours": [0, 1]}, "fewer, better trades"))
        self.assertIsNone(parse_challenger("CHALLENGER: NONE"))
        self.assertIsNone(parse_challenger("CHALLENGER: risk_percent=5"))          # not on the menu

    def test_policy_rules(self):
        base = default_policy()
        rec = {"votes": {"a": "BUY", "b": "BUY", "c": "HOLD"}, "probs": {}, "strats": {}, "trend": "SELL",
               "spread": 0.0001, "atr": 0.001, "time": T0}
        self.assertEqual(policy_side(base, rec, set())[0], "BUY")
        self.assertIsNone(policy_side({**base, "min_votes": 3}, rec, set())[0])
        self.assertIsNone(policy_side({**base, "trend_filter": "with_d1"}, rec, set())[0])
        self.assertIsNone(policy_side({**base, "block_server_hours": [(T0 // 3600) % 24]}, rec, set())[0])
        self.assertIsNone(policy_side({**base, "max_spread_atr": 0.05}, rec, set())[0])
        self.assertIsNone(policy_side({**base, "min_prob_edge": 0.1}, rec, set())[0])       # no probs = no edge
        lone = dict(rec, votes={"a": "SELL", "b": "HOLD", "c": "HOLD"})
        self.assertIsNone(policy_side(base, lone, set())[0])
        self.assertEqual(policy_side({**base, "allow_lone": True}, lone, set())[0], "SELL")
        rec_s = dict(rec, strats={"a": ["liquidity_sweep"], "b": []})
        self.assertIsNone(policy_side({**base, "skip_unproven_only": True}, rec_s, {"liquidity_sweep"})[0])

    def test_winner_is_promoted_forward_only(self):
        d1_trend(self.market / "EURUSD_D1.csv", rising=False)            # D1 trend says SELL
        cid = self.brain.add_challenger({"trend_filter": "with_d1"}, by="claude", reason="respect the trend")
        self.assertEqual(cid, "c1")
        # every day the AIs buy against the trend and the market falls: the challenger (skip) beats the champion
        self.daily(25, {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("SELL")}, "down")
        self.assertEqual(self.brain.champion_params()["trend_filter"], "with_d1")
        self.assertTrue(any("PROMOTED" in e for e in self.brain.events))
        # the new champion is live: a counter-trend majority is no longer traded
        live = {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("SELL")}
        self.brain.record_calls(req("live"), live, self.market)          # the bridge always records first
        d = self.brain.decide(req("live"), live)
        self.assertEqual(d["decision"], "NONE")
        self.assertIn("D1 trend", d["reason"])
        self.assertEqual(self.brain.revert_champion()["trend_filter"], "off")
        self.assertEqual(self.brain.champion_params()["trend_filter"], "off")

    def test_loser_is_retired(self):
        cid = self.brain.add_challenger({"min_votes": 3})
        self.daily(25, {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("HOLD")}, "up")
        ch = self.brain.stats()["challengers"][cid]
        self.assertEqual(ch["status"], "retired")
        self.assertIn("worse", ch["note"])
        self.assertEqual(self.brain.champion_params()["min_votes"], 2)

    def test_not_enough_days_no_verdict(self):
        cid = self.brain.add_challenger({"min_votes": 3})
        self.daily(10, {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("HOLD")}, "up")
        self.assertEqual(self.brain.stats()["challengers"][cid]["status"], "active")
        ev = self.brain.evaluate_challenger(cid)
        self.assertEqual(ev["days"], 10)
        self.assertLess(ev["diff_per_day"], 0)

    def test_manual_mode_waits(self):
        brain = Brain(self.dir / "s2", AIS, {"auto_promote": False})
        self.brain = brain
        d1_trend(self.market / "EURUSD_D1.csv", rising=False)
        cid = brain.add_challenger({"trend_filter": "with_d1"})
        self.daily(25, {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("SELL")}, "down")
        self.assertEqual(brain.stats()["challengers"][cid]["status"], "ready")
        self.assertEqual(brain.champion_params()["trend_filter"], "off")
        brain.promote_challenger(cid)
        self.assertEqual(brain.champion_params()["trend_filter"], "with_d1")

    def test_geometry_challenger_graded_and_live(self):
        cid = self.brain.add_challenger({"sl_atr": 2.0, "tp_atr": 4.0})
        self.daily(3, {"chatgpt": ans("BUY"), "claude": ans("BUY"), "gemini": ans("HOLD")}, "up")
        rec = next(iter(self.brain.stats()["requests"].values()))
        self.assertIn("2/4", rec["out"])
        self.assertEqual(self.brain.evaluate_challenger(cid)["days"], 3)
        self.brain.promote_challenger(cid)
        d = self.brain.decide(req("g"), {a: ans("BUY", sl=1.0999) for a in AIS})
        self.assertAlmostEqual(1.1001 - d["sl"], 0.0020, places=5)          # fixed 2 ATR stop, AI level ignored

    def test_slots_and_duplicates(self):
        self.assertIsNone(self.brain.add_challenger({"min_votes": 2}))      # same as champion
        self.assertIsNotNone(self.brain.add_challenger({"min_votes": 3}))
        self.assertIsNone(self.brain.add_challenger({"min_votes": 3}))      # duplicate
        self.assertIsNotNone(self.brain.add_challenger({"allow_lone": True}))
        self.assertIsNotNone(self.brain.add_challenger({"trend_filter": "with_d1"}))
        self.assertIsNone(self.brain.add_challenger({"max_spread_atr": 0.1}))   # 3 running already
        self.assertTrue(self.brain.retire_challenger("c1"))
        self.assertIsNotNone(self.brain.add_challenger({"max_spread_atr": 0.1}))
        self.assertAlmostEqual(self.brain.evaluate_challenger("c4")["t_needed"], 2.24, places=2)   # bar rises: 4 tried

    def test_research_proposes_challenger(self):
        text = """WATCHLIST_ADD: NONE
CHALLENGER: min_prob_edge=0.15 | only trade when we are clearly directional
LESSONS:
- one"""
        r = parse_research(text)
        self.assertEqual(r["challenger"][0], {"min_prob_edge": 0.15})
        self.assertEqual(r["lessons"], ["one"])
        log = self.brain.apply_research("2026-12-01", {"gemini": r}, [], ["EURUSD"], 4, 2)
        self.assertEqual(len(log["challengers"]), 1)
        self.assertEqual(self.brain.stats()["challengers"]["c1"]["by"], "gemini")
        self.assertIn("c1", self.brain.champion_text())


class TestFeedbackAB(BrainCase):
    def test_half_get_their_own_record_only(self):
        on = [Brain.feedback_on(f"r{i}") for i in range(400)]
        self.assertTrue(150 < sum(on) < 250)
        self.assertEqual(Brain.feedback_on("r1"), Brain.feedback_on("r1"))
        self.run_rounds(3, lambda i: {"chatgpt": ans("BUY"), "claude": ans("SELL"), "gemini": ans("HOLD")})
        ctx = self.brain.learning_context("claude", "EURUSD", feedback=True)
        self.assertIn("YOUR OWN TRACK RECORD", ctx)
        for rival in ("chatgpt", "gemini", "SCOREBOARD"):
            self.assertNotIn(rival, ctx)
        self.assertNotIn("TRACK RECORD", self.brain.learning_context("claude", "EURUSD", feedback=False))

    def test_feedback_split(self):
        self.brain.record_calls(dict(req("r1"), feedback="on"), {"chatgpt": ans("BUY")})
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        self.brain.grade_pending(self.market)
        self.assertIn("feedback:on", self.brain.splits()["chatgpt"])


if __name__ == "__main__":
    unittest.main()
