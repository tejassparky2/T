"""Comprehensive unit tests for TriVote v3 learning.py (proper dual-stream ledger & stats)."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from features import Bar
from learning import (
    Brain,
    Ledger,
    LedgerTampered,
    adwin_detect,
    bhy_fdr_adjusted,
    cusum_alarm,
    file_key,
    normalize_levels,
    simulate_trade,
    three_way_barrier_outcome,
)


def write_bars_csv(path: Path, rows: list[tuple[int, float, float, float, float]]):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["time,open,high,low,close"]
    for t, o, h, l, c in rows:
        lines.append(f"{t},{o:.5f},{h:.5f},{l:.5f},{c:.5f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_req(req_id="20261129_100000_EURUSD", sym="EURUSD", bid=1.1000, ask=1.1002, atr=0.0020, srv_t=1700000000):
    return {
        "id": req_id,
        "symbol": sym,
        "market_key": file_key(sym),
        "bid": str(bid),
        "ask": str(ask),
        "atr": str(atr),
        "sl_atr": "1.5",
        "tp_atr": "2.5",
        "digits": "5",
        "server_time": str(srv_t),
        "created_unix": str(srv_t),
        "bar_seconds": "3600",
    }


def ok_vote(dec="BUY", verdict="APPROVE", p_up=0.60, p_dn=0.20, p_no=0.20, sl=1.0970, tp=1.1052,
            model_id="m-1", strats=None, cites_news=False, sources=None):
    return {
        "ok": True,
        "model_id": model_id,
        "decision": dec,
        "judge_verdict": verdict,
        "regime": "TREND",
        "p_up": p_up,
        "p_down": p_dn,
        "p_neither": p_no,
        "sl": sl,
        "tp": tp,
        "strategies": strats if strats is not None else ["trend_pullback_v3"],
        "falsification": "break below ema50",
        "cites_news": cites_news,
        "news_sources": sources or [],
        "rationale": "aligned trend pullback",
    }


class TestTriVoteV3Learning(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.mkt = self.root / "market"
        self.mkt.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_tamper_evident_ledger_hash_chain(self):
        p = self.state / "points.jsonl"
        led = Ledger(p)
        led.append("test", x=1)
        led.append("test", x=2)
        # Re-open intact
        led2 = Ledger(p)
        self.assertEqual(len(led2.entries), 2)
        # Tamper with first entry payload
        lines = p.read_text(encoding="utf-8").splitlines()
        e0 = json.loads(lines[0])
        e0["e"]["x"] = 999
        lines[0] = json.dumps(e0)
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaises(LedgerTampered):
            Ledger(p)

    def test_no_intra_bar_lookahead_and_m1_answer_time_grading(self):
        brain = Brain(self.state, ["openai", "claude", "gemini"])
        # Request created at t=1700000000, answered 35s later at 1700000035 -> first valid M1 bar is 1700000060!
        req = make_req(srv_t=1700000000)
        brain.record_calls(
            req,
            {
                "openai": ok_vote("BUY", sl=1.0970, tp=1.1052),
                "claude": ok_vote("HOLD", p_up=0.30, p_dn=0.30, p_no=0.40, sl=0, tp=0),
                "gemini": {"ok": False, "model_id": "g-1", "error": "HTTP 429"},
            },
            answer_unix=1700000035,
            answer_server_time=1700000035,
        )
        # M1 bar at 1700000000 (BEFORE answer!) hits SL=1.0960 -> MUST BE IGNORED (no lookahead!)
        # M1 bar at 1700000060 (AFTER answer!) hits TP=1.1060 -> MUST BE GRADED WIN!
        bars = [
            (1700000000, 1.1000, 1.1005, 1.0950, 1.1000),  # before answer_server_time
            (1700000060, 1.1002, 1.1065, 1.1000, 1.1060),  # hits TP & +1.5*ATR barrier!
            (1700000120, 1.1060, 1.1062, 1.1055, 1.1060),  # forming bar (dropped by drop_forming=True)
        ]
        write_bars_csv(self.mkt / "EURUSD_M1.csv", bars)
        n = brain.grade_pending(self.mkt)
        self.assertEqual(n, 2)  # openai + claude (gemini was reliability error, not a prediction)

        bd = brain.board()
        # OpenAI won (~+1.56R after spread/comm)
        self.assertEqual(bd["openai"]["trades"], 1)
        self.assertGreater(bd["openai"]["mean_ep_r"], 1.4)
        # Claude HOLD scored 0.0 on decision stream, NO HOLD penalty, and still received a Brier score!
        self.assertEqual(bd["claude"]["trades"], 0)
        self.assertEqual(bd["claude"]["holds"], 1)
        self.assertEqual(brain._ai["claude"]["decision_pts"], [0.0])
        self.assertEqual(len(brain._ai["claude"]["brier_scores"]), 1)
        # Gemini 429 went to separate reliability stream (0 trades, 0 decision penalty, uptime=0%)
        self.assertEqual(bd["gemini"]["errors"], 1)
        self.assertEqual(bd["gemini"]["uptime"], 0.0)
        self.assertEqual(bd["gemini"]["trades"], 0)
        self.assertEqual(brain._ai["gemini"]["total_decision_pts"], 0.0)

    def test_fill_json_reconciliation_updates_graded_entry(self):
        brain = Brain(self.state, ["openai"])
        req = make_req(bid=1.1000, ask=1.1002, atr=0.0020, srv_t=1700000000)
        brain.record_calls(req, {"openai": ok_vote("BUY", sl=1.0970, tp=1.1052)}, answer_unix=1700000010, answer_server_time=1700000010)
        # Suppose actual broker fill slipped adversely to 1.1010 with commission_price=0.0002
        brain.record_fill(req["id"], {
            "direction": "BUY", "fill_price": 1.1010, "commission_price": 0.0002,
            "slippage_price": 0.0008, "dry_run": False,
        })
        bars = [
            (1700000060, 1.1010, 1.1060, 1.1005, 1.1055),  # hits TP 1.1052
            (1700000120, 1.1055, 1.1056, 1.1050, 1.1052),  # forming
        ]
        write_bars_csv(self.mkt / "EURUSD_M1.csv", bars)
        brain.grade_pending(self.mkt)
        # Risk from fill=1.1010 to SL=1.0970 is 0.0040; reward to TP=1.1052 is 0.0042; comm_r=0.0002/0.0040=0.05 -> net_r = 1.05 - 0.05 = 1.00
        self.assertAlmostEqual(brain._ai["openai"]["episode_r"][0], 1.0, places=2)

    def test_episode_overlap_and_per_ai_usd_cluster_dedup_and_restart_parity(self):
        brain = Brain(self.state, ["openai", "claude"])
        t0 = 1700000000
        # 1) Same bar: BOTH openai and claude buy EURUSD AND GBPUSD (both short USD!)
        r_eu = make_req("20261129_100000_EURUSD", "EURUSD", 1.1000, 1.1002, 0.0020, t0)
        r_gb = make_req("20261129_100000_GBPUSD", "GBPUSD", 1.2500, 1.2502, 0.0025, t0)
        brain.record_calls(r_eu, {"openai": ok_vote("BUY", sl=1.0970, tp=1.1052), "claude": ok_vote("BUY", sl=1.0970, tp=1.1052)}, t0 + 10, t0 + 10)
        brain.record_calls(r_gb, {"openai": ok_vote("BUY", sl=1.2462, tp=1.2565), "claude": ok_vote("BUY", sl=1.2462, tp=1.2565)}, t0 + 10, t0 + 10)
        # 2) Overlapping repeat BUY EURUSD 1 hour later (inside 12h episode!) -> MUST be flagged overlap (w_eff=0)
        r_eu2 = make_req("20261129_110000_EURUSD", "EURUSD", 1.1010, 1.1012, 0.0020, t0 + 3600)
        brain.record_calls(r_eu2, {"openai": ok_vote("BUY", sl=1.0980, tp=1.1062)}, t0 + 3610, t0 + 3610)

        eu_bars = [
            (t0 + 60, 1.1002, 1.1060, 1.1000, 1.1055),
            (t0 + 3660, 1.1012, 1.1070, 1.1010, 1.1065),
            (t0 + 3720, 1.1065, 1.1066, 1.1060, 1.1065),
        ]
        gb_bars = [
            (t0 + 60, 1.2502, 1.2570, 1.2500, 1.2568),
            (t0 + 120, 1.2568, 1.2570, 1.2565, 1.2568),
        ]
        write_bars_csv(self.mkt / "EURUSD_M1.csv", eu_bars)
        write_bars_csv(self.mkt / "GBPUSD_M1.csv", gb_bars)
        brain.grade_pending(self.mkt)

        bd = brain.board()
        # Both openai and claude got 1.0 (EURUSD) + 0.30 (correlated GBPUSD) = 1.30 n_eff!
        # Rival AIs do NOT down-weight each other, and overlapping repeat EURUSD added 0.0!
        self.assertAlmostEqual(bd["openai"]["n_eff"], 1.3, places=2)
        self.assertAlmostEqual(bd["claude"]["n_eff"], 1.3, places=2)
        # Strategy credited once per (strategy, symbol, bar_bucket) -> 2 independent episodes total (EURUSD + GBPUSD), NOT 4!
        st = brain.strategy_table()["trend_pullback_v3"]
        self.assertAlmostEqual(st["n_eff"], 1.3, places=2)

        # Restart parity: fresh Brain loaded from disk MUST match live incremental Brain identically!
        reloaded = Brain(self.state, ["openai", "claude"])
        self.assertEqual(reloaded.board(), bd)
        self.assertEqual(reloaded._episode_until, brain._episode_until)
        self.assertEqual(reloaded._cluster_windows, brain._cluster_windows)
        self.assertEqual(reloaded._clim_seen_reqs, brain._clim_seen_reqs)

    def test_model_version_partitioning_and_equal_live_weights(self):
        brain = Brain(self.state, ["openai", "claude", "gemini"])
        t0 = 1700000000
        req1 = make_req("20261129_100000_EURUSD", "EURUSD", 1.1000, 1.1002, 0.0020, t0)
        brain.record_calls(req1, {"openai": ok_vote("BUY", model_id="gpt-4.1-2025-04-14")}, t0 + 5, t0 + 5)
        req2 = make_req("20261130_100000_EURUSD", "EURUSD", 1.1000, 1.1002, 0.0020, t0 + 86400)
        brain.record_calls(req2, {"openai": ok_vote("BUY", model_id="gpt-5-2026-08-01")}, t0 + 86405, t0 + 86405)

        bars = [
            (t0 + 60, 1.1002, 1.1060, 1.1000, 1.1055),
            (t0 + 86460, 1.1002, 1.1005, 1.0965, 1.0968),
            (t0 + 86520, 1.0968, 1.0970, 1.0965, 1.0968),
        ]
        write_bars_csv(self.mkt / "EURUSD_M1.csv", bars)
        brain.grade_pending(self.mkt)
        self.assertIn("openai::gpt-4.1-2025-04-14", brain._model_stats)
        self.assertIn("openai::gpt-5-2026-08-01", brain._model_stats)
        bd = brain.board()
        # Equal live weights enforced (1.0)
        self.assertEqual(bd["openai"]["live_weight"], 1.0)
        self.assertEqual(bd["claude"]["live_weight"], 1.0)

    def test_hybrid_judge_veto_and_downward_only_cap(self):
        brain = Brain(self.state, ["openai", "claude", "gemini"], {"mode": "hybrid_judge", "max_risk_mult": 1.0})
        req = make_req()
        cand = {"signal": "BUY", "strategy": "trend_pullback_v3", "sl": 1.0970, "tp": 1.1052, "risk_scale": 1.5}
        # 2 VETOs block the quant candidate
        dec_veto = brain.decide(
            req,
            {
                "openai": ok_vote("HOLD", verdict="VETO"),
                "claude": ok_vote("HOLD", verdict="VETO"),
                "gemini": ok_vote("BUY", verdict="APPROVE"),
            },
            quant_candidate=cand,
            record=False,
        )
        self.assertEqual(dec_veto["decision"], "NONE")
        self.assertTrue(dec_veto["vetoed"])

        # 2 APPROVEs approve, capped downward-only at <= 1.0 (even though candidate asked 1.5!)
        dec_app = brain.decide(
            req,
            {
                "openai": ok_vote("BUY", verdict="APPROVE"),
                "claude": ok_vote("BUY", verdict="APPROVE"),
                "gemini": ok_vote("HOLD", verdict="HALF_SIZE"),
            },
            quant_candidate=cand,
            record=False,
        )
        self.assertEqual(dec_app["decision"], "BUY")
        self.assertLessEqual(dec_app["mult"], 1.0)

        # Uncorroborated news halves sizing and 3/3 news-citing triggers sync_news_alert
        dec_news = brain.decide(
            req,
            {
                "openai": ok_vote("BUY", verdict="APPROVE", cites_news=True, sources=["fed"]),
                "claude": ok_vote("BUY", verdict="APPROVE", cites_news=True, sources=["fed"]),
                "gemini": ok_vote("BUY", verdict="APPROVE", cites_news=True, sources=["fed"]),
            },
            quant_candidate={"signal": "BUY", "strategy": "trend_pullback_v3", "sl": 1.0970, "tp": 1.1052, "risk_scale": 1.0},
            calendar_csv="time,currency,importance,event\n",  # no corroborating USD/EUR high event!
            record=False,
        )
        self.assertEqual(dec_news["mult"], 0.5)
        self.assertTrue(dec_news["sync_news_alert"])

    def test_broker_suffix_bias_resolution_and_proper_brier_bias(self):
        brain = Brain(self.state, ["openai"])
        # Broker uses XAUUSD.m -> file_key = XAUUSD_m
        write_bars_csv(self.mkt / "XAUUSD_m_M1.csv", [(1700000000, 2650.0, 2652.0, 2649.0, 2650.0)])
        write_bars_csv(self.mkt / "XAUUSD_m_D1.csv", [
            (1699920000, 2630.0, 2648.0, 2628.0, 2645.0),
            (1700006400, 2645.0, 2680.0, 2640.0, 2675.0),  # closes UP (> 2650)
        ])
        # LLM emits normalized "XAUUSD" (no .m suffix!) -> must resolve to XAUUSD.m (fixes bug G3!)
        brain.record_biases(
            "2026-11-29", "openai",
            {"XAUUSD": {"p_up": 0.85, "note": "bullish"}},
            self.mkt, available=["XAUUSD.m", "EURUSD.m"], watchlist=["XAUUSD.m"],
        )
        self.assertEqual(len(brain._pending_bias), 1)
        # Add next day D1 bar so day closes
        write_bars_csv(self.mkt / "XAUUSD_m_D1.csv", [
            (1699920000, 2630.0, 2648.0, 2628.0, 2645.0),
            (1700006400, 2645.0, 2680.0, 2640.0, 2675.0),
            (1700092800, 2675.0, 2676.0, 2674.0, 2675.5),
        ])
        n = brain.grade_pending(self.mkt)
        self.assertEqual(n, 1)
        # Proper Brier bias score: 0.30 * (1 - 4*(0.85 - 1.0)^2) = 0.30 * (1 - 0.09) = +0.273
        self.assertAlmostEqual(brain._ai["openai"]["bias_pts"][0], 0.273, places=3)

    def test_drift_detectors_fdr_and_stats_helpers(self):
        # CUSUM stays silent on positive returns, fires on sustained negative drift
        self.assertFalse(cusum_alarm([0.2] * 40)["alarm"])
        self.assertTrue(cusum_alarm([-0.8] * 40, h_sigma=10.0)["alarm"])
        # ADWIN detects sudden drop from 85% wins to 10% wins
        self.assertTrue(adwin_detect([1.0] * 30 + [0.0] * 30, delta=0.05)["drift"])
        self.assertFalse(adwin_detect([1.0, 0.0] * 20, delta=0.01)["drift"])
        # BHY FDR increases p-values monotonically and stays in [0, 1]
        qs = bhy_fdr_adjusted({"s1": 0.001, "s2": 0.02, "s3": 0.20}, total_trials=10)
        self.assertTrue(all(0.0 <= q <= 1.0 for q in qs.values()))
        self.assertLess(qs["s1"], qs["s2"])
        self.assertLess(qs["s2"], qs["s3"])
        # Three-way barrier outcome & tie handling
        bars = [
            Bar(100, 1.1000, 1.1035, 1.0995, 1.1032),  # hits +1.5*0.002=1.1030 first
        ]
        self.assertEqual(three_way_barrier_outcome(1.1000, 0.0020, 1.5, bars, 500), "UP_FIRST")
        # Both barriers hit in same bar -> conservative tie = SL in simulate_trade, ambiguous=True
        both_bar = [Bar(100, 1.1000, 1.1060, 1.0960, 1.1010)]
        sim = simulate_trade("BUY", 1.1000, 1.0970, 1.1050, both_bar, 0.0002, 500, 0.04)
        self.assertIsNotNone(sim)
        self.assertEqual(sim[0], "SL")
        self.assertTrue(sim[2])

    def test_scientific_validation_suite_and_veto_alpha_report(self):
        brain = Brain(self.state, ["openai", "claude"])
        # Populate 8 UTC days of shadow streams (quant_only approved wins, vetoed loses!)
        for d in range(8):
            t_day = 1700000000 + d * 86400
            for sym, hit_tp, vetoed in [("EURUSD", True, False), ("GBPUSD", False, True)]:
                req = make_req(f"202611{10+d:02d}_100000_{sym}", sym, 1.1000, 1.1002, 0.0020, t_day)
                brain.record_shadow_stream("quant_only", req, "BUY", 1.0970, 1.1052, answer_server_time=t_day + 5, vetoed=vetoed)
                if not vetoed:
                    brain.record_shadow_stream("hybrid_judge", req, "BUY", 1.0970, 1.1052, answer_server_time=t_day + 5)
                bar_hi = 1.1060 if hit_tp else 1.1005
                bar_lo = 1.0998 if hit_tp else 1.0960
                csv_p = self.mkt / f"{sym}_M1.csv"
                prev = csv_p.read_text(encoding="utf-8").splitlines()[1:] if csv_p.exists() else []
                prev.append(f"{t_day + 60},1.1002,{bar_hi:.5f},{bar_lo:.5f},{1.1055 if hit_tp else 1.0965:.5f}")
                prev.append(f"{t_day + 120},1.1002,1.1003,1.1001,1.1002")
                csv_p.write_text("time,open,high,low,close\n" + "\n".join(prev) + "\n", encoding="utf-8")
        # Append trailing forming bar so last real bar isn't dropped
        for sym in ("EURUSD", "GBPUSD"):
            csv_p = self.mkt / f"{sym}_M1.csv"
            with open(csv_p, "a", encoding="utf-8") as f:
                f.write(f"{1700000000 + 10 * 86400},1.1000,1.1001,1.0999,1.1000\n")

        brain.grade_pending(self.mkt)
        rep = brain.ab_report_text()
        self.assertIn("VETO ALPHA", rep)
        self.assertIn("lift=+", rep)  # approved (+R) minus vetoed (-R) > 0!
        self.assertIn("95% day-boot CI [", rep)


if __name__ == "__main__":
    unittest.main()
