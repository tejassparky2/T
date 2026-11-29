"""Adaptive layer: strategy library, regime, RL contextual bandit, ML meta-model, and its integration."""
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import adaptive as A  # noqa: E402
from learning import Bar, Brain  # noqa: E402
from test_learning import AIS, T0, ans, req, rows, write_bars  # noqa: E402


def trend_bars(n, step, start=1.1, spacing=3600, t0=T0 - 400 * 3600, wiggle=0.0003):
    out, p = [], start
    for i in range(n):
        o, p = p, p + step
        out.append(Bar(t0 + i * spacing, o, max(o, p) + wiggle, min(o, p) - wiggle, p))
    return out


def feats(**kw):
    f = {"d1_trend": 0, "trend_strength": 0.0, "vol_pct": 0.5, "slope_h1": 0.0, "ret20": 0.0, "z20": 0.0,
         "range_pos": 0.5, "hour": 10, "_close": 1.1000, "_open": 1.0995, "_prev_low": 1.0990, "_prev_high": 1.1005,
         "_prev_close": 1.0995, "_ema20": 1.0995, "_ema20_prev": 1.0994, "_hh": 1.1010, "_ll": 1.0980,
         "_atr_h1": 0.0010, "_step": 0.005}
    f.update(kw)
    return f


class TestStrategiesAndRegime(unittest.TestCase):
    def test_signals(self):
        self.assertEqual(A.strategy_signals(feats(d1_trend=1)).get("trend_pullback"), "BUY")
        self.assertEqual(A.strategy_signals(feats(_close=1.1012, d1_trend=1)).get("breakout_20"), "BUY")
        self.assertNotIn("breakout_20", A.strategy_signals(feats(_close=1.1012, d1_trend=-1)))   # not against trend
        self.assertEqual(A.strategy_signals(feats(z20=2.5)).get("mean_reversion"), "SELL")
        self.assertNotIn("mean_reversion", A.strategy_signals(feats(z20=2.5, d1_trend=1)))     # only without trend
        self.assertEqual(A.strategy_signals(feats(ret20=1.5, slope_h1=0.3)).get("momentum_h1"), "BUY")
        rb = A.strategy_signals(feats(_prev_close=1.0995, _close=1.1015))                       # crosses 1.1000
        self.assertEqual(rb.get("round_break"), "BUY")
        self.assertNotIn("round_break", A.strategy_signals(feats(_prev_close=1.0995, _close=1.1001)))  # 0.1 ATR: not decisive

    def test_features_and_regime(self):
        f = A.compute_features(trend_bars(80, 0.0005), trend_bars(70, 0.004, spacing=86400, t0=T0 - 80 * 86400), 10)
        self.assertEqual(f["d1_trend"], 1)
        self.assertGreater(f["ret20"], 1)
        self.assertTrue(A.regime_of(f).startswith("up-"))
        self.assertIsNone(A.compute_features(trend_bars(30, 0.0005), trend_bars(70, 0.004), 10))      # too short
        self.assertEqual(A.round_step(1.0850, 5), 0.005)
        self.assertEqual(A.round_step(152.30, 3), 0.5)
        self.assertEqual(A.round_step(2650.0, 2, "XAUUSD"), 50.0)


class TestBandit(unittest.TestCase):
    def test_learns_the_better_arm_per_regime(self):
        rng = random.Random(1)
        good = [rng.gauss(0.4, 1.0) for _ in range(150)]
        bad = [rng.gauss(-0.3, 1.0) for _ in range(150)]
        arm_reg = {("good", "up-lovol"): good, ("bad", "up-lovol"): bad,
                   ("good", "range-lovol"): bad, ("bad", "range-lovol"): good}       # roles swap by regime
        arm_all = {"good": good + bad, "bad": bad + good}
        cands = {"good": "BUY", "bad": "SELL"}
        up = [A.bandit_choice(f"r{i}", cands, "up-lovol", arm_reg, arm_all)["arm"] for i in range(300)]
        rg = [A.bandit_choice(f"r{i}", cands, "range-lovol", arm_reg, arm_all)["arm"] for i in range(300)]
        self.assertGreater(up.count("good") / 300, 0.95)
        self.assertGreater(rg.count("bad") / 300, 0.95)           # it adapts to the regime

    def test_explores_without_data_and_is_reproducible(self):
        picks = [A.bandit_choice(f"r{i}", {"a": "BUY", "b": "SELL"}, "up-lovol", {}, {})["arm"] for i in range(400)]
        self.assertTrue(0.15 < picks.count("a") / 400 < 0.6)       # explores both (and sometimes stays flat)
        self.assertGreater(picks.count(None), 0)
        self.assertEqual(A.bandit_choice("x", {"a": "BUY"}, "r", {}, {}), A.bandit_choice("x", {"a": "BUY"}, "r", {}, {}))

    def test_avoids_losing_arms(self):
        bad = [-0.5] * 200
        picks = [A.bandit_choice(f"r{i}", {"bad": "BUY"}, "up-lovol", {("bad", "up-lovol"): bad}, {"bad": bad})["arm"]
                 for i in range(200)]
        self.assertEqual(picks.count("bad"), 0)                    # flat beats a proven loser


class TestMetaModel(unittest.TestCase):
    def test_ridge_recovers_a_real_relationship(self):
        rng = random.Random(3)
        samples = []
        for _ in range(600):
            f = feats(d1_trend=rng.choice([-1, 0, 1]), ret20=rng.uniform(-2, 2))
            side = rng.choice(["BUY", "SELL"])
            x = A.candidate_vector(f, "momentum_h1", side, {})
            samples.append((x, 0.4 * x[1] + rng.gauss(0, 1.0)))      # with-trend trades earn +0.4R
        w = A.fit_ridge(samples, 20.0)
        self.assertGreater(w[1], 0.25)
        with_trend = A.meta_choice(w, feats(d1_trend=1), {"momentum_h1": "BUY"}, {})
        against = A.meta_choice(w, feats(d1_trend=1), {"momentum_h1": "SELL"}, {})
        self.assertEqual(with_trend["side"], "BUY")
        self.assertIsNone(against["side"])
        self.assertIsNone(A.meta_choice(None, feats(), {"x": "BUY"}, {})["side"])   # no model yet -> flat


class TestIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.market = self.dir / "market"
        self.market.mkdir()
        write_bars(self.market / "EURUSD_H1.csv", trend_bars(80, 0.0005))
        write_bars(self.market / "EURUSD_D1.csv", trend_bars(70, 0.004, spacing=86400, t0=T0 - 80 * 86400))
        self.brain = Brain(self.dir / "state", AIS)

    def tearDown(self):
        self.tmp.cleanup()

    def test_view_recorded_graded_and_seeded(self):
        r = req("r1")
        answers = {a: ans("BUY") for a in AIS}
        self.brain.record_calls(r, answers, self.market)
        self.brain.decide(r, answers)
        rec = self.brain.stats()["requests"]["r1"]
        self.assertTrue(rec["regime"].startswith("up-"))
        self.assertEqual(rec["strat"].get("momentum_h1"), "BUY")
        self.assertEqual(rec["vote"], "BUY")
        write_bars(self.market / "EURUSD_M15.csv", rows(T0, "up"))
        self.brain.grade_pending(self.market)
        arms = self.brain.arms_table()
        self.assertEqual(arms["momentum_h1"]["episodes"], 1)
        self.assertGreater(arms["ai_vote"]["net_r"], 1.5)
        self.assertEqual(len(self.brain.seed_adaptive_challengers()), 2)
        self.assertEqual(self.brain.seed_adaptive_challengers(), [])                 # only once
        self.assertIn("ADAPTIVE LAYER", self.brain.analytics_text(n_perm=20))

    def test_bandit_as_champion_drives_live_decisions(self):
        cid = self.brain.add_challenger({"decision_source": "bandit"})
        self.brain.promote_challenger(cid)
        flat_ais = {a: ans("HOLD") for a in AIS}          # AIs hold, but the strategies have signals
        decided = []
        for i in range(40):
            r = req(f"b{i}")
            self.brain.record_calls(r, flat_ais, self.market)
            decided.append(self.brain.decide(r, flat_ais))
        trades = [d for d in decided if d["decision"] != "NONE"]
        self.assertTrue(trades)                            # the bandit trades strategy signals without an AI majority
        self.assertTrue(all("by bandit" in d["reason"] for d in trades))
        self.assertTrue(all(d["mult"] <= 0.5 for d in trades))   # still exploring: small size
        self.assertTrue(all(abs(d["sl"]) > 0 for d in trades))   # fixed geometry when no AI levels exist


if __name__ == "__main__":
    unittest.main()
