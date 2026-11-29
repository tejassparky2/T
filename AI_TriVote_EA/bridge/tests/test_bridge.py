"""Bridge-level tests that need no real CLI: provider pause on usage limits, fallback, CSV export."""
import asyncio
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_bridge  # noqa: E402


def make_bridge(tmp: Path, providers: dict) -> ai_bridge.Bridge:
    cfg = json.loads(json.dumps(ai_bridge.DEFAULT_CONFIG))
    cfg["state_dir"] = str(tmp / "state")
    cfg["providers"] = providers
    return ai_bridge.Bridge(cfg)


class TestCooldown(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.calls = []
        self.orig = ai_bridge.run_cli

    def tearDown(self):
        ai_bridge.run_cli = self.orig
        self.tmp.cleanup()

    def fake(self, behaviour):
        async def run_cli(name, spec, workdir, prompt, images, timeout, web, domains):
            self.calls.append((name, bool(spec.get("env"))))
            return behaviour(name, spec)
        ai_bridge.run_cli = run_cli

    def ask(self, b):
        return asyncio.run(b.ask_all(self.dir, "p", [], False, 10))

    def test_usage_limit_pauses_provider(self):
        def beh(name, spec):
            if name == "gemini":
                raise RuntimeError("exit code 1: Quota exceeded for quota metric 'requests per day'")
            return "DECISION: HOLD", "m"
        self.fake(beh)
        b = make_bridge(self.dir, {"claude": {"bin": "claude"}, "gemini": {"bin": "gemini"}})
        r1 = self.ask(b)
        self.assertIn("Quota", r1["gemini"][1])
        self.assertGreater(b.paused("gemini"), 29 * 60)
        r2 = self.ask(b)
        self.assertIn("paused", r2["gemini"][1])
        self.assertEqual(sum(1 for n, _ in self.calls if n == "gemini"), 1)     # not called again while paused
        self.assertEqual(r2["claude"][0], "DECISION: HOLD")
        b.pause["gemini"]["until"] = 0                                          # pause over, still limited
        self.ask(b)
        self.assertEqual(b.pause["gemini"]["minutes"], 60)                      # doubles

    def test_success_resets_and_plain_errors_pause_briefly(self):
        state = {"fail": True}

        def beh(name, spec):
            if state["fail"]:
                raise RuntimeError("timed out after 420s")
            return "DECISION: HOLD", "m"
        self.fake(beh)
        b = make_bridge(self.dir, {"claude": {"bin": "claude"}})
        self.ask(b)
        self.ask(b)
        self.assertEqual(b.paused("claude"), 0)
        self.ask(b)                                                             # 3rd error in a row
        self.assertGreater(b.paused("claude"), 4 * 60)
        b.pause["claude"]["until"] = 0
        state["fail"] = False
        self.assertEqual(self.ask(b)["claude"][0], "DECISION: HOLD")
        self.assertEqual(b.pause["claude"]["errors"], 0)

    def test_fallback_used_while_primary_paused(self):
        def beh(name, spec):
            if not spec.get("env"):
                raise RuntimeError("429 Too Many Requests")
            return "DECISION: BUY", "api-model"
        self.fake(beh)
        b = make_bridge(self.dir, {"claude": {"bin": "claude", "fallback": {"env": {"ANTHROPIC_API_KEY": "x"}}}})
        r1 = self.ask(b)
        self.assertEqual(r1["claude"][2], "api-model (fallback)")
        self.calls.clear()
        r2 = self.ask(b)
        self.assertEqual(r2["claude"][2], "api-model (fallback)")
        self.assertEqual(self.calls, [("claude", True)])                        # primary skipped while paused


class TestExport(unittest.TestCase):
    def test_export_tables(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_learning import T0, ans, req, rows, write_bars
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            b = make_bridge(d, {"chatgpt": {"bin": "codex"}, "claude": {"bin": "claude"}})
            market = d / "market"
            market.mkdir()
            r = req("r1")
            b.brain.record_calls(r, {"chatgpt": ans("BUY"), "claude": ans("BUY")}, market)
            b.brain.decide(r, {"chatgpt": ans("BUY"), "claude": ans("BUY")})
            b.brain.add_challenger({"min_votes": 3})
            write_bars(market / "EURUSD_M15.csv", rows(T0, "up"))
            b.brain.grade_pending(market)
            counts = ai_bridge.export_csv(b.brain, d / "out")
            self.assertEqual(counts["decisions.csv"], 1)
            self.assertEqual(counts["challengers.csv"], 1)
            with open(d / "out" / "requests.csv") as f:
                req_rows = list(csv.DictReader(f))
            self.assertEqual(req_rows[0]["vote_chatgpt"], "BUY")
            self.assertNotEqual(req_rows[0]["score_if_buy"], "")
            with open(d / "out" / "calls.csv") as f:
                ais = {row["ai"] for row in csv.DictReader(f)}
            self.assertTrue({"chatgpt", "claude", "_ensemble", "_random"} <= ais)


class TestAuditFixes(unittest.TestCase):
    """Regressions for bugs found by the Gemini audit (gemini_works/DEEP_AUDIT_AND_BLUEPRINT.md)."""

    def test_echoed_template_is_not_a_vote(self):
        self.assertEqual(ai_bridge.parse_answer("format:\nDECISION: BUY or SELL or HOLD\nCONFIDENCE: 0-100")[0], "ERROR")
        self.assertEqual(ai_bridge.parse_answer("DECISION: BUY/SELL/HOLD")[0], "ERROR")
        self.assertEqual(ai_bridge.parse_answer("**DECISION:** SELL")[0], "SELL")

    def test_gold_thousands_separator(self):
        self.assertEqual(ai_bridge.parse_answer("DECISION: SELL\nSTOP_LOSS: 2,650.50\nTAKE_PROFIT: 2,600")[2:],
                         (2650.5, 2600.0))
        self.assertEqual(ai_bridge.to_price("1,0850"), 1.085)            # decimal comma still works
        self.assertEqual(ai_bridge.to_price("1.0850"), 1.085)

    def test_claude_read_is_scoped_to_request_folder(self):
        argv, *_ = ai_bridge.build_claude({"bin": "claude"}, Path("/tmp/req"), "p", [], True, ["reuters.com"])
        allowed = argv[argv.index("--allowedTools") + 1]
        self.assertIn("Read(./**)", allowed)
        self.assertNotIn(",Read,", "," + allowed + ",")

    def test_bias_on_suffixed_symbol_is_recorded(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from learning import Bar, Brain, parse_research
        from test_learning import T0, write_bars
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "m").mkdir()
            write_bars(d / "m" / "XAUUSD_m_D1.csv", [Bar(T0 - (20 - i) * 86400, 2600, 2610, 2590, 2600) for i in range(20)], False)
            write_bars(d / "m" / "XAUUSD_m_M15.csv", [Bar(T0, 2600, 2600, 2600, 2600)], False)
            b = Brain(d / "s", ["gemini"])
            r = parse_research("WATCHLIST_ADD: NONE\nBIAS: XAUUSD=BULLISH P_UP=70")
            b.record_biases("2026-12-01", "gemini", r["bias"], d / "m", r["p_up"], ["XAUUSD.m", "EURUSD.m"])
            rec = list(b.stats()["pending_bias"].values())
            self.assertEqual((rec[0]["symbol"], rec[0]["p_up"]), ("XAUUSD.m", 0.7))


if __name__ == "__main__":
    unittest.main()
