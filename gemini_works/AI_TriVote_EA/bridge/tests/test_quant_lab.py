"""Unit tests for TriVote v3 offline sealed Quant Lab (quant_lab.py)."""

import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from features import Bar
from quant_lab import QuantLab, backtest_template, cscv_pbo, deflated_sharpe_ratio, inv_normal_cdf


def make_synthetic_h1_series(n: int = 360) -> list[Bar]:
    rng = random.Random(7)
    bars: list[Bar] = []
    px = 1.1000
    t = 1700000000
    for i in range(n):
        drift = 0.0003 if (i // 90) % 2 == 0 else -0.00025
        ret = drift + rng.gauss(0, 0.0010)
        o = px
        c = px + ret
        h = max(o, c) + abs(rng.gauss(0.0005, 0.0002))
        l = min(o, c) - abs(rng.gauss(0.0005, 0.0002))
        bars.append(Bar(t + i * 3600, o, h, l, c))
        px = c
    return bars


class TestQuantLabV3(unittest.TestCase):
    def test_inv_normal_cdf_accuracy(self):
        self.assertAlmostEqual(inv_normal_cdf(0.5), 0.0, places=5)
        self.assertAlmostEqual(inv_normal_cdf(0.975), 1.95996, places=3)
        self.assertAlmostEqual(inv_normal_cdf(0.025), -1.95996, places=3)

    def test_deflated_sharpe_ratio_penalizes_multiple_testing(self):
        rng = random.Random(11)
        rets = [0.15 + rng.gauss(0, 0.9) for _ in range(80)]
        dsr_1 = deflated_sharpe_ratio(rets, n_trials=1)
        dsr_200 = deflated_sharpe_ratio(rets, n_trials=200)
        self.assertGreater(dsr_1["dsr"], dsr_200["dsr"])
        self.assertGreater(dsr_200["sr0"], dsr_1["sr0"])
        self.assertGreater(dsr_1["mintrl"], 0.0)

    def test_cscv_pbo_distinguishes_true_edge_from_noise(self):
        rng = random.Random(19)
        # Case A: Column 0 has clear positive edge in every time block, columns 1..5 are negative
        mat_edge = []
        for _ in range(40):
            row = [0.8 + rng.gauss(0, 0.2)] + [-0.3 + rng.gauss(0, 0.4) for _ in range(5)]
            mat_edge.append(row)
        pbo_edge = cscv_pbo(mat_edge, s_blocks=8)
        self.assertLess(pbo_edge, 0.10)

        # Case B: Pure zero-mean noise across 12 strategies -> PBO near ~0.50 (fails overfitting gate!)
        mat_noise = [[rng.gauss(0, 1.0) for _ in range(12)] for _ in range(40)]
        pbo_noise = cscv_pbo(mat_noise, s_blocks=8)
        self.assertGreater(pbo_noise, 0.30)

    def test_backtest_template_next_bar_open_and_quant_lab_trial_persistence(self):
        bars = make_synthetic_h1_series(360)
        trades = backtest_template(bars, "EURUSD", {"template": "trend_pullback", "params": {"adx_min": 14.0}})
        self.assertIsInstance(trades, list)
        self.assertGreater(len(trades), 0)
        for tr in trades:
            self.assertIn("entry_idx", tr)
            self.assertIn("exit_idx", tr)
            self.assertGreater(tr["exit_idx"], tr["entry_idx"])
            self.assertIn(tr["side"], ("BUY", "SELL"))

        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            lab1 = QuantLab(state)
            ev1 = lab1.evaluate_proposal(bars, "EURUSD", {"template": "trend_pullback", "params": {"adx_min": 15.0}})
            self.assertEqual(ev1["trial_num"], 1)
            # Reload fresh QuantLab instance -> cumulative trial counter MUST persist!
            lab2 = QuantLab(state)
            ev2 = lab2.evaluate_proposal(bars, "EURUSD", {"template": "osler_breakout", "params": {"adx_min": 15.0}})
            self.assertEqual(ev2["trial_num"], 2)


if __name__ == "__main__":
    unittest.main()
