"""End-to-end async integration tests for TriVote v3 ai_bridge.py."""

import asyncio
import datetime as dt
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_bridge
from providers import ProviderResult


def write_bars_csv(path: Path, n: int, start_price: float, step: float, start_ts: int, tf_sec: int, spread_hilo: float = 0.0014):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["time,open,high,low,close"]
    px = start_price
    for i in range(n):
        o = px
        c = px + step
        h = max(o, c) + spread_hilo * 0.5
        l = min(o, c) - spread_hilo * 0.5
        lines.append(f"{start_ts + i * tf_sec},{o:.5f},{h:.5f},{l:.5f},{c:.5f}")
        px = c
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestBridgeEndToEndV3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bridge_dir = self.root / "AIBridge"
        (self.bridge_dir / "market").mkdir(parents=True)
        (self.bridge_dir / "context").mkdir(parents=True)
        (self.bridge_dir / "control").mkdir(parents=True)
        self.state_dir = self.root / "state"

        # Seed market CSVs for EURUSD.m and XAUUSD.m
        ts_ldn = int(dt.datetime(2026, 11, 25, 10, 0, tzinfo=dt.timezone.utc).timestamp())
        write_bars_csv(self.bridge_dir / "market" / "EURUSD_m_D1.csv", 90, 1.0500, 0.0008, ts_ldn - 90 * 86400, 86400, 0.0040)
        write_bars_csv(self.bridge_dir / "market" / "EURUSD_m_H4.csv", 90, 1.0800, 0.0005, ts_ldn - 90 * 14400, 14400, 0.0020)
        write_bars_csv(self.bridge_dir / "market" / "EURUSD_m_H1.csv", 85, 1.0900, 0.0004, ts_ldn - 85 * 3600, 3600, 0.0014)
        write_bars_csv(self.bridge_dir / "market" / "EURUSD_m_M1.csv", 40, 1.1200, 0.0001, ts_ldn - 40 * 60, 60, 0.0005)
        write_bars_csv(self.bridge_dir / "market" / "XAUUSD_m_D1.csv", 90, 2500.0, 2.0, ts_ldn - 90 * 86400, 86400, 12.0)
        write_bars_csv(self.bridge_dir / "market" / "XAUUSD_m_H4.csv", 90, 2600.0, 0.8, ts_ldn - 90 * 14400, 14400, 6.0)
        write_bars_csv(self.bridge_dir / "market" / "XAUUSD_m_H1.csv", 85, 2630.0, 0.4, ts_ldn - 85 * 3600, 3600, 4.0)
        write_bars_csv(self.bridge_dir / "market" / "XAUUSD_m_M1.csv", 40, 2660.0, 0.1, ts_ldn - 40 * 60, 60, 1.0)

        (self.bridge_dir / "context" / "watchlist_current.txt").write_text("EURUSD.m\nXAUUSD.m\n", encoding="utf-8")
        (self.bridge_dir / "context" / "symbols_available.txt").write_text("EURUSD.m\nXAUUSD.m\nGBPUSD.m\n", encoding="utf-8")
        (self.bridge_dir / "context" / "calendar.csv").write_text("time,currency,importance,event,actual,forecast,previous\n", encoding="utf-8")
        # Plant private deals.csv that MUST NEVER be sent to any LLM!
        (self.bridge_dir / "context" / "deals.csv").write_text("SECRET_ACCOUNT_BALANCE=999999\n", encoding="utf-8")

        self.cfg = json.loads(json.dumps(ai_bridge.DEFAULT_CONFIG))
        self.cfg["bridge_dir"] = str(self.bridge_dir)
        self.cfg["state_dir"] = str(self.state_dir)
        self.cfg["news"]["enabled"] = False
        self.cfg["learning"]["mode"] = "direct_vote"

    def tearDown(self):
        self.tmp.cleanup()

    def test_parallel_batch_processing_fill_ingestion_vision_ab_and_stale_recovery(self):
        bridge = ai_bridge.Bridge(self.cfg)
        bridge.root = self.bridge_dir
        bridge.cfg["ab_vision_sample_rate"] = 1.0  # force vision A/B shadow test when PNGs exist

        now = int(time.time())
        req1 = self.bridge_dir / "20261125_100000_EURUSD_m"
        req2 = self.bridge_dir / "20261125_100000_XAUUSD_m"
        req1.mkdir()
        req2.mkdir()
        (req1 / "1_EURUSD_m_H4.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        (req1 / "request.txt").write_text(
            f"id={req1.name}\nsymbol=EURUSD.m\nmarket_key=EURUSD_m\ncreated_unix={now}\nserver_time={now}\n"
            "bid=1.1240\nask=1.1242\natr=0.0020\nsl_atr=1.5\ntp_atr=2.5\ndigits=5\nbar_seconds=3600\nimages=1_EURUSD_m_H4.png\n",
            encoding="utf-8",
        )
        (req1 / "ready.flag").write_text("ready", encoding="utf-8")
        # Plant a stale processing.flag (old mtime) on req2 to verify automatic crash recovery!
        (req2 / "request.txt").write_text(
            f"id={req2.name}\nsymbol=XAUUSD.m\nmarket_key=XAUUSD_m\ncreated_unix={now}\nserver_time={now}\n"
            "bid=2664.00\nask=2664.40\natr=5.00\nsl_atr=1.5\ntp_atr=2.5\ndigits=2\nbar_seconds=3600\nimages=\n",
            encoding="utf-8",
        )
        (req2 / "ready.flag").write_text("ready", encoding="utf-8")
        pflag = req2 / "processing.flag"
        pflag.write_text("0", encoding="utf-8")
        old_t = now - 500
        os.utime(pflag, (old_t, old_t))

        seen_prompts: list[str] = []
        vision_calls = {"n": 0}

        async def fake_query(name, spec, sys_p, usr_p, imgs, schema, sname, timeout):
            seen_prompts.append(usr_p)
            if imgs:
                vision_calls["n"] += 1
            return ProviderResult(
                ok=True,
                provider=name,
                transport="api",
                data={
                    "decision": "BUY", "judge_verdict": "APPROVE", "regime": "TREND",
                    "p_up": 0.65, "p_down": 0.15, "p_neither": 0.20,
                    "sl": 0, "tp": 0, "strategies": ["trend_pullback_v3"],
                    "falsification": "break ema", "cites_news": False, "news_sources": [], "rationale": "ok",
                },
                model_id=f"{name}-v3-test",
                latency_sec=0.1,
            )

        with patch("ai_bridge.query_provider", side_effect=fake_query):
            batch = bridge.pending_batch()
            self.assertEqual(len(batch), 2)  # both EURUSD.m and recovered XAUUSD.m in ONE parallel batch!
            async def run_batch():
                await asyncio.gather(*(bridge.process_one(r) for r in batch))
            asyncio.run(run_batch())

        self.assertTrue((req1 / "response.txt").exists())
        self.assertTrue((req2 / "response.txt").exists())
        self.assertTrue((req1 / "features.json").exists())
        self.assertGreater(vision_calls["n"], 0)  # shadow vision A/B fired on req1!
        self.assertIn("decision=BUY|", (req1 / "response.txt").read_text(encoding="utf-8"))

        # Verify ZERO account data leaked into prompts
        for p in seen_prompts:
            self.assertNotIn("SECRET_ACCOUNT_BALANCE", p)

        # Simulate EA writing fill.json and verify bridge ingests it + writes heartbeat
        (req1 / "fill.json").write_text(json.dumps({
            "req": req1.name, "symbol": "EURUSD.m", "direction": "BUY",
            "fill_price": 1.1243, "commission_price": 0.0001, "dry_run": True,
        }), encoding="utf-8")
        bridge._ingest_fills()
        self.assertIn(req1.name, bridge.brain._fills)
        bridge.write_heartbeat()
        self.assertTrue((self.bridge_dir / "control" / "heartbeat.txt").exists())

    def test_daily_research_zero_account_leak_and_suffix_resolution(self):
        bridge = ai_bridge.Bridge(self.cfg)
        bridge.root = self.bridge_dir
        captured: list[str] = []

        async def fake_query(name, spec, sys_p, usr_p, imgs, schema, sname, timeout):
            captured.append(usr_p)
            return ProviderResult(
                ok=True,
                provider=name,
                transport="api",
                data={
                    "market_summary": "Steady G10 session.",
                    "biases": [{"symbol": "XAUUSD", "p_up": 0.72, "note": "bid"}],
                    "watchlist_add": ["GBPUSD"],
                    "watchlist_remove": [],
                    "strategy_retire": [],
                    "lab_proposal": None,
                },
                model_id=f"{name}-res",
            )

        with patch("ai_bridge.query_provider", side_effect=fake_query):
            asyncio.run(bridge.run_research("2026-11-29"))

        self.assertTrue(captured)
        for p in captured:
            self.assertNotIn("SECRET_ACCOUNT_BALANCE", p)
        # XAUUSD normalized bias resolved to broker's XAUUSD.m!
        self.assertTrue(any(b["symbol"] == "XAUUSD.m" for b in bridge.brain._pending_bias.values()))
        # GBPUSD resolved to GBPUSD.m and added to watchlist!
        self.assertIn("GBPUSD.m", bridge.brain.stats()["watchlist"])
        self.assertTrue((self.state_dir / "brief_latest.md").exists())

    def test_prune_old_requests_and_dotenv_loader(self):
        bridge = ai_bridge.Bridge(self.cfg)
        bridge.root = self.bridge_dir
        old_png_dir = self.bridge_dir / "20261101_000000_EURUSD"
        ancient_dir = self.bridge_dir / "20260901_000000_EURUSD"
        old_png_dir.mkdir()
        ancient_dir.mkdir()
        png = old_png_dir / "1_EURUSD_H4.png"
        png.write_bytes(b"png")
        now = time.time()
        os.utime(old_png_dir, (now - 20 * 86400, now - 20 * 86400))
        os.utime(ancient_dir, (now - 45 * 86400, now - 45 * 86400))

        bridge.prune_old_requests()
        self.assertFalse(png.exists())       # >14d PNG deleted
        self.assertTrue(old_png_dir.exists())  # <30d folder kept
        self.assertFalse(ancient_dir.exists())  # >30d folder deleted

        # Verify load_dotenv loads KEY=VAL without overwriting existing env
        env_file = self.root / ".env"
        env_file.write_text("# comment\nTRIVOTE_TEST_KEY='hello_arm'\n", encoding="utf-8")
        os.environ.pop("TRIVOTE_TEST_KEY", None)
        ai_bridge.load_dotenv(env_file)
        self.assertEqual(os.environ.get("TRIVOTE_TEST_KEY"), "hello_arm")
        os.environ.pop("TRIVOTE_TEST_KEY", None)


if __name__ == "__main__":
    unittest.main()
