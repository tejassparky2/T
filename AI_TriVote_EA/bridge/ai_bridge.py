"""
AI TriVote bridge  -  MT5 EA  <->  Codex CLI (ChatGPT) / Claude Code (Claude) / Gemini CLI (Gemini)

No API keys and no browser: each AI is asked through its official command-line tool, logged in
with your normal ChatGPT / Claude / Google account (same subscription as the chat apps).

What it does
------------
* For every request the EA writes (one per watchlist symbol, each new M15 bar) it asks all three AIs
  in parallel - with the 4 chart screenshots, the EA's data, web access, and a LEARNING CONTEXT
  (scoreboard, the AI's own graded calls, the strategy library, today's research brief).
* Every call is recorded in a hash-chained ledger and later graded against real prices (learning.py).
  Points -> vote weights -> benching; strategies are promoted / retired by their points.
* The decision is a points-weighted majority (at least 2 agreeing active AIs); response.txt tells the
  EA the side, SL/TP and a bounded risk multiplier.
* Once a day (research.time_utc) all three AIs do deep web research + a review of all previous
  trades; they vote to add/remove forex & metals symbols and propose / retire strategies.

Usage
-----
    python3 ai_bridge.py --check          # CLIs installed? MT5 folder found?
    python3 ai_bridge.py --test           # ask all 3 a tiny question
    python3 ai_bridge.py --scores         # print scoreboard + strategy library
    python3 ai_bridge.py --verify         # verify the ledger hash chain
    python3 ai_bridge.py --research-now   # run today's deep research now
    python3 ai_bridge.py                  # normal run
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import glob
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from learning import Brain, LedgerTampered, parse_lean, parse_research, parse_strategies

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
log = logging.getLogger("ai_bridge")

DEFAULT_CONFIG: dict = {
    # Full path to <MT5 data folder>/MQL5/Files/AIBridge.  "" = auto-detect
    "bridge_dir": "",
    # Points ledger + research archive. Keep it OUTSIDE the MT5 folder.
    "state_dir": str(HERE / "state"),
    "poll_seconds": 2,
    "answer_timeout_seconds": 420,
    "max_request_age_seconds": 900,
    "web_access": {"trades": True, "research": True},
    "learning": {},                                   # overrides for learning.DEFAULT_LEARNING
    "research": {"enabled": True, "time_utc": "06:30", "weekdays_only": True, "timeout_seconds": 1500},
    "watchlist": {"max_symbols": 4, "votes_needed": 2},
    "providers": {
        "chatgpt": {"enabled": True, "bin": "codex", "model": "",
                    "extra_args": ["-c", "model_reasoning_effort=\"high\""]},
        "claude": {"enabled": True, "bin": "claude", "model": "opus", "extra_args": []},
        "gemini": {"enabled": True, "bin": "gemini", "model": "", "extra_args": []},
    },
}

DECISION_RE = re.compile(r"DECISION\s*[:\-]\s*\**\s*(BUY|SELL|HOLD)", re.I)
CONF_RE = re.compile(r"CONFIDENCE\s*[:\-]\s*\**\s*(\d{1,3})", re.I)
SL_RE = re.compile(r"STOP[_\s]*LOSS\s*[:\-]\s*\**\s*([0-9]+(?:[.,][0-9]+)?)", re.I)
TP_RE = re.compile(r"TAKE[_\s]*PROFIT\s*[:\-]\s*\**\s*([0-9]+(?:[.,][0-9]+)?)", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


# --------------------------------------------------------------------------------------------
def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            user = json.load(f)
        for name, override in (user.pop("providers", None) or {}).items():
            cfg["providers"].setdefault(name, {}).update(override)
        for k in ("web_access", "research", "watchlist", "learning"):
            if isinstance(user.get(k), dict):
                cfg[k].update(user.pop(k))
        cfg.update(user)
    return cfg


def find_bridge_dir(cfg: dict) -> Path | None:
    if cfg.get("bridge_dir"):
        return Path(os.path.expanduser(cfg["bridge_dir"]))
    patterns = []
    if os.name == "nt":
        patterns.append(os.path.join(os.environ.get("APPDATA", ""), "MetaQuotes", "Terminal", "*", "MQL5", "Files"))
    else:
        home = os.path.expanduser("~")
        for prefix in [os.environ.get("WINEPREFIX", ""), f"{home}/.mt5", f"{home}/.wine"]:
            if prefix:
                patterns.append(f"{prefix}/drive_c/Program Files/MetaTrader 5*/MQL5/Files")
                patterns.append(f"{prefix}/drive_c/users/*/AppData/Roaming/MetaQuotes/Terminal/*/MQL5/Files")
    found = [Path(p) for pat in patterns for p in glob.glob(pat)]
    if not found:
        return None
    with_bridge = [p for p in found if (p / "AIBridge").exists()]
    pick = max(with_bridge or found, key=lambda p: p.stat().st_mtime)
    if len(found) > 1:
        log.info("Several MT5 data folders found, using %s (set bridge_dir in config.json to override)", pick)
    return pick / "AIBridge"


def parse_answer(text: str) -> tuple[str, int, float, float]:
    """Return (decision, confidence, sl, tp) using the LAST occurrence of each field."""
    def last(rx):
        m = rx.findall(text or "")
        return m[-1] if m else None

    dec = (last(DECISION_RE) or "").upper()
    if dec not in ("BUY", "SELL", "HOLD"):
        return "ERROR", 0, 0.0, 0.0
    conf = int(last(CONF_RE) or 0)
    sl = float((last(SL_RE) or "0").replace(",", "."))
    tp = float((last(TP_RE) or "0").replace(",", "."))
    return dec, max(0, min(conf, 100)), sl, tp


def read_kv(path: Path) -> dict:
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def read_text(path: Path, max_lines: int = 0, tail: bool = False) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
    if max_lines and len(lines) > max_lines:
        lines = (lines[:1] + lines[-max_lines:]) if tail else lines[:max_lines]
    return "\n".join(lines)


def write_atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------------------------------
# CLI builders: (argv, stdin_text, file_with_final_answer_or_None)
# The AIs get READ-ONLY tools (+ web). None of them can write files or run commands,
# which is what makes the points system impossible to tamper with.
# --------------------------------------------------------------------------------------------
def note(web: bool) -> str:
    s = "You are answering an automated trading system. Do not run commands and do not edit files. "
    s += "You MAY use web search / web fetch for current news and data.\n\n" if web else "Just analyse and answer.\n\n"
    return s


def build_codex(spec, workdir: Path, prompt: str, images: list[Path], web: bool):
    out = workdir / f"_codex_last_{os.getpid()}_{id(prompt)}.txt"
    argv = [spec["bin"]] + (["--search"] if web else []) + [
        "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only", "--color", "never",
        "-C", str(workdir), "-o", str(out)]
    if spec.get("model"):
        argv += ["-m", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    argv += [f"--image={p}" for p in images]
    head = note(web) + ("The chart screenshots are attached to this message.\n\n" if images else "")
    return argv, head + prompt, out


def build_claude(spec, workdir: Path, prompt: str, images: list[Path], web: bool):
    tools = "Read,WebSearch,WebFetch" if web else "Read"
    argv = [spec["bin"], "-p", "--output-format", "text", "--no-session-persistence",
            "--tools", tools, "--allowedTools", tools, "--permission-mode", "dontAsk"]
    if spec.get("model"):
        argv += ["--model", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    head = note(web)
    if images:
        head += ("First use the Read tool to look at these chart screenshot files (they are images):\n"
                 + "\n".join(f"  {p}" for p in images) + "\n\n")
    return argv, head + prompt, None


def build_gemini(spec, workdir: Path, prompt: str, images: list[Path], web: bool):
    head = note(web)
    if images:
        head += "Chart screenshots: " + " ".join(f"@{p.name}" for p in images) + "\n\n"
    argv = [spec["bin"], "--skip-trust", "--output-format", "text"]
    if web:
        argv += ["--allowed-tools", "google_web_search", "web_fetch"]
    if spec.get("model"):
        argv += ["-m", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    argv += ["-p", head + prompt]
    return argv, "", None


BUILDERS = {"chatgpt": build_codex, "claude": build_claude, "gemini": build_gemini}


async def run_cli(name: str, spec: dict, workdir: Path, prompt: str, images: list[Path], timeout: int,
                  web: bool) -> str:
    argv, stdin_text, out_file = BUILDERS[spec.get("type", name)](spec, workdir, prompt, images, web)
    argv[0] = shutil.which(argv[0]) or argv[0]
    t0 = time.time()
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=str(workdir),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "NO_COLOR": "1", "TERM": "dumb"},
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin_text.encode("utf-8")), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"timed out after {timeout}s")
    text = ""
    if out_file and out_file.exists():
        text = out_file.read_text(encoding="utf-8", errors="ignore")
        out_file.unlink(missing_ok=True)
    if not text.strip():
        text = out.decode("utf-8", errors="ignore")
    text = ANSI_RE.sub("", text).strip()
    log.info("%s: answered in %.0fs (exit %s)", name, time.time() - t0, proc.returncode)
    if proc.returncode != 0 and "DECISION" not in text.upper() and "WATCHLIST_ADD" not in text.upper():
        msg = ANSI_RE.sub("", err.decode("utf-8", errors="ignore")).strip()[-600:]
        raise RuntimeError(f"exit code {proc.returncode}: {msg or text[-600:]}")
    return text


# --------------------------------------------------------------------------------------------
class Bridge:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.providers = {n: s for n, s in cfg["providers"].items() if s.get("enabled", True)}
        self.state = Path(os.path.expanduser(cfg["state_dir"]))
        if not self.state.is_absolute():
            self.state = HERE / self.state
        self.state.mkdir(parents=True, exist_ok=True)
        self.brain = Brain(self.state, list(self.providers), cfg.get("learning"))
        self.root: Path | None = None
        self.research_task: asyncio.Task | None = None
        self.last_housekeeping = 0.0

    # ---- folders inside MQL5/Files/AIBridge
    def sub(self, name: str) -> Path:
        return self.root / name

    async def ask_all(self, workdir: Path, prompts: dict[str, str] | str, images: list[Path], web: bool,
                      timeout: int) -> dict[str, tuple[str, str]]:
        async def one(name, spec):
            p = prompts[name] if isinstance(prompts, dict) else prompts
            try:
                return name, (await run_cli(name, spec, workdir, p, images, timeout, web), "")
            except Exception as e:
                log.error("%s failed: %s", name, e)
                return name, ("", str(e))
        return dict(await asyncio.gather(*(one(n, s) for n, s in self.providers.items())))

    def brief(self) -> str:
        return read_text(self.state / "brief_latest.md")

    def lessons(self, ai: str) -> str:
        return read_text(self.state / f"lessons_{ai}.md")

    # ---- one trading request ------------------------------------------------------------
    async def process(self, req: Path):
        meta = read_kv(req / "request.txt")
        meta.setdefault("id", req.name)
        sym = meta.get("symbol", "?")
        base = (req / "prompt.txt").read_text(encoding="utf-8-sig", errors="ignore")
        images = [(req / n).resolve() for n in meta.get("images", "").split(",") if n and (req / n).exists()]
        log.info("=== %s  %s  (%d charts) ===", req.name, sym, len(images))
        (req / "processing.flag").write_text("1")

        brief = self.brief()
        prompts = {ai: self.brain.learning_context(ai, sym, brief, self.lessons(ai)) + base + self.brain.output_extra()
                   for ai in self.providers}
        raw = await self.ask_all(req.resolve(), prompts, images, self.cfg["web_access"]["trades"],
                                 self.cfg["answer_timeout_seconds"])

        parsed = {}
        for name, (text, err) in raw.items():
            (req / f"answer_{name}.txt").write_text(text or f"ERROR: {err}", encoding="utf-8")
            dec, conf, sl, tp = parse_answer(text) if text else ("ERROR", 0, 0.0, 0.0)
            parsed[name] = {"decision": dec, "confidence": conf, "sl": sl, "tp": tp,
                            "strategies": parse_strategies(text) if dec in ("BUY", "SELL") else [],
                            "lean": parse_lean(text) if dec == "HOLD" else "NONE"}

        if "bid" in meta and "ask" in meta:
            self.brain.record_calls(meta, parsed)       # locked in before any outcome is known
            d = self.brain.decide(meta, parsed)
        else:                                           # old EA without price data: plain majority
            votes = [p["decision"] for p in parsed.values()]
            side = next((s for s in ("BUY", "SELL") if votes.count(s) >= 2), "NONE")
            d = {"decision": side, "sl": 0, "tp": 0, "mult": 1.0, "reason": "plain majority (old EA)"}

        board = self.brain.board()
        lines = []
        for name, p in parsed.items():
            b = board.get(name, {})
            log.info("  %-8s -> %-5s conf %3d  SL %s  TP %s  %s  w=%.2f%s", name,
                     p["decision"] + (f"(lean {p['lean']})" if p["decision"] == "HOLD" else ""), p["confidence"],
                     p["sl"], p["tp"], ",".join(p["strategies"]) or "-", b.get("weight", 1),
                     " (benched)" if b.get("benched") else "")
            lines.append(f"{name}={p['decision']}|{p['confidence']}|{p['sl']}|{p['tp']}|w{b.get('weight', 1)}"
                         f"{'|benched' if b.get('benched') else ''}")
        reason = re.sub(r"[|\r\n]+", " ", d["reason"])[:200]
        lines.append(f"decision={d['decision']}|{d['sl']}|{d['tp']}|{d['mult']}|{reason}")
        log.info("  DECISION %s  SL %s TP %s  risk x%s  (%s)", d["decision"], d["sl"], d["tp"], d["mult"], reason)
        write_atomic(req / "response.txt", "\n".join(lines) + "\n")
        self.write_control()

    # ---- grading, control files, research schedule --------------------------------------
    def write_control(self):
        ctrl = self.sub("control")
        board = self.brain.board()
        txt = "AI points:\n" + "\n".join(
            f"  {n}: {b['total']:+.2f} (w {b['weight']:.2f}{', benched' if b['benched'] else ''})"
            for n, b in sorted(board.items(), key=lambda kv: -kv[1]["total"]))
        write_atomic(ctrl / "scoreboard.txt", txt + "\n")
        write_atomic(ctrl / "track.txt", "\n".join(self.brain.track_symbols()) + "\n")
        wl = self.brain.stats()["watchlist"]
        if wl:
            write_atomic(ctrl / "watchlist.txt", "\n".join(wl) + "\n")

    def housekeeping(self):
        if time.time() - self.last_housekeeping < 60:
            return
        self.last_housekeeping = time.time()
        n = self.brain.grade_pending(self.sub("market"))
        if n:
            log.info("Graded %d call(s). Scoreboard:\n%s", n, self.brain.scoreboard_text())
        if self.brain.stats()["watchlist"] is None:
            current = [s for s in read_text(self.sub("context") / "watchlist_current.txt").splitlines() if s.strip()]
            if current:
                self.brain._append("watchlist", symbols=current, date="init", added=[], removed=[])
        self.write_control()
        self.maybe_start_research()

    def research_due(self) -> str | None:
        rc = self.cfg["research"]
        if not rc.get("enabled", True):
            return None
        now = dt.datetime.now(dt.timezone.utc)
        if rc.get("weekdays_only", True) and now.weekday() >= 5:
            return None
        hh, mm = (int(x) for x in rc.get("time_utc", "06:30").split(":"))
        today = now.strftime("%Y-%m-%d")
        if (now.hour, now.minute) >= (hh, mm) and self.brain.stats()["last_research"] != today:
            return today
        return None

    def maybe_start_research(self):
        if self.research_task and not self.research_task.done():
            return
        date = self.research_due()
        if date:
            self.research_task = asyncio.create_task(self.research(date))

    def research_prompt(self, ai: str, date: str) -> str:
        b, ctx = self.brain, self.sub("context")
        wl = b.stats()["watchlist"] or []
        maxs = self.cfg["watchlist"]["max_symbols"]
        avail = [s for s in read_text(ctx / "symbols_available.txt").splitlines() if s.strip()]
        per_sym = "\n".join(f"  {s}: {b.symbol_text(s).strip()}" for s in wl) or "  (none)"
        return f"""You are {ai}, one of three AI analysts that run an automated forex & metals trading system together.
Today is {date} (UTC). This is the DAILY DEEP RESEARCH before the trading day. Take your time and be thorough.

STEP 1 - Research today's market on the web: overnight / Asian-session moves, central-bank decisions and speakers,
today's economic releases with expectations, bond yields and the US dollar index, risk sentiment (equity futures,
VIX), gold/silver drivers, oil (for CAD/NOK), and major geopolitical headlines. Prefer primary and reputable sources.

STEP 2 - Review ALL previous performance below: which calls, symbols and strategies earned points, which lost, and why.

STEP 3 - Decide: daily bias per symbol, watchlist changes, strategy changes, and lessons for your own calls today.

ACCOUNT:
{read_text(ctx / "account.txt")}

CURRENT WATCHLIST (max {maxs} symbols): {", ".join(wl) or "(empty)"}
FOREX & METALS SYMBOLS AVAILABLE AT THE BROKER: {", ".join(avail[:150]) or "(unknown)"}

ECONOMIC CALENDAR (server time, medium + high impact, next 36h):
{read_text(ctx / "calendar.csv", max_lines=70)}

CLOSED TRADES OF THIS ACCOUNT (last 30 days):
{read_text(ctx / "deals.csv", max_lines=60, tail=True)}

SCOREBOARD (computed from real prices - you cannot change it):
{b.scoreboard_text()}

YOUR LAST GRADED CALLS:
{b.recent_calls_text(ai, 20)}

PERFORMANCE BY SYMBOL (average R per AI):
{per_sym}

STRATEGY LIBRARY:
{b.strategies_text()}

SCORING RULES:
{b.scoring_rules_text()}
  Your BIAS calls are graded at the close of today's D1 candle against the price now: correct
  +{b.cfg['bias_points']:.2f}, wrong -{b.cfg['bias_points']:.2f}, NEUTRAL +/-{b.cfg['bias_points'] / 3:.2f}.

YESTERDAY'S SHARED BRIEF:
{self.brief()[:1500] or "(none)"}

YOUR PREVIOUS LESSONS:
{self.lessons(ai)[:800] or "(none)"}

RULES FOR CHANGES: a symbol is added/removed only if at least {self.cfg['watchlist']['votes_needed']} of the 3 AIs vote for it,
forex & metals only, from the available list, max {maxs} symbols. A new strategy starts on PROBATION and must earn
points to become active; poor strategies are retired automatically by their points.

End your answer with EXACTLY this block (plain text, no tables):
MARKET_SUMMARY: <max 10 lines: today's key drivers, levels and events to watch>
BIAS: SYMBOL=BULLISH or BEARISH or NEUTRAL   (one line per watchlist symbol and per symbol you propose to add)
WATCHLIST_ADD: SYMBOL, SYMBOL   (or NONE)
WATCHLIST_REMOVE: SYMBOL   (or NONE)
STRATEGY_NEW: short_name | precise entry, stop and exit rules   (or NONE - max 1)
STRATEGY_RETIRE: name   (or NONE)
LESSONS:
- up to 5 short, concrete lessons for your own calls today
"""

    async def research(self, date: str):
        if self.root is None:
            return
        log.info("=== DAILY RESEARCH %s: asking all AIs (web on) ===", date)
        wd = self.state / "research" / date
        wd.mkdir(parents=True, exist_ok=True)
        prompts = {ai: self.research_prompt(ai, date) for ai in self.providers}
        raw = await self.ask_all(wd, prompts, [], self.cfg["web_access"]["research"],
                                 self.cfg["research"]["timeout_seconds"])
        results = {}
        for ai, (text, err) in raw.items():
            (wd / f"answer_{ai}.txt").write_text(text or f"ERROR: {err}", encoding="utf-8")
            r = parse_research(text)
            results[ai] = r
            if r["ok"]:
                self.brain.record_biases(date, ai, r["bias"], self.sub("market"))
                if r["lessons"]:
                    (self.state / f"lessons_{ai}.md").write_text(
                        f"{date}:\n" + "\n".join(f"- {x}" for x in r["lessons"]) + "\n", encoding="utf-8")
            log.info("  %-8s research %s: bias %s add %s remove %s new %s retire %s", ai,
                     "ok" if r["ok"] else "INVALID", r["bias"], r["add"], r["remove"],
                     r["new_strategy"][0] if r["new_strategy"] else "-", r["retire"])
        current = self.brain.stats()["watchlist"] or \
            [s for s in read_text(self.sub("context") / "watchlist_current.txt").splitlines() if s.strip()]
        avail = [s for s in read_text(self.sub("context") / "symbols_available.txt").splitlines() if s.strip()]
        changes = self.brain.apply_research(date, results, avail, current, self.cfg["watchlist"]["max_symbols"],
                                            self.cfg["watchlist"]["votes_needed"])
        (wd / "parsed.json").write_text(json.dumps({"results": results, "changes": changes}, indent=2,
                                                   default=list), encoding="utf-8")
        # shared brief: everyone's summary + bias consensus + what changed
        brief = [f"Research {date} (UTC)"]
        for ai, r in results.items():
            if r["ok"] and r["summary"]:
                brief.append(f"[{ai}] {r['summary']}")
        syms = sorted({s for r in results.values() for s in r["bias"]})
        for s in syms:
            votes = {}
            for ai, r in results.items():
                if s in r["bias"]:
                    votes.setdefault(r["bias"][s], []).append(ai)
            brief.append(f"BIAS {s}: " + "; ".join(f"{k} ({', '.join(v)})" for k, v in votes.items()))
        if any(changes.values()):
            brief.append("Changes today: " + json.dumps(changes))
        text = "\n".join(brief)
        (wd / "brief.md").write_text(text, encoding="utf-8")
        write_atomic(self.state / "brief_latest.md", text)
        self.write_control()
        log.info("=== DAILY RESEARCH done. Changes: %s", changes)

    # ---- request queue ------------------------------------------------------------------
    def pending(self) -> list[Path]:
        if not self.root.exists():
            return []
        newest: dict[str, Path] = {}
        for d in sorted((p for p in self.root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime):
            if d.name in ("context", "control", "market") or not (d / "ready.flag").exists():
                continue
            if any((d / f).exists() for f in ("response.txt", "expired.flag", "skipped.flag", "processing.flag")):
                continue
            sym = read_kv(d / "request.txt").get("symbol", "")
            if sym in newest:                                   # only the newest request per symbol
                (newest[sym] / "skipped.flag").write_text("superseded")
            newest[sym] = d
        return sorted(newest.values(), key=lambda p: p.stat().st_mtime)

    async def run(self):
        while True:
            try:
                if self.root is None:
                    self.root = find_bridge_dir(self.cfg)
                    if self.root is None:
                        log.warning("MT5 data folder not found yet - set bridge_dir in config.json")
                        await asyncio.sleep(30)
                        continue
                    log.info("Watching %s  (AIs: %s)  state: %s", self.root, ", ".join(self.providers), self.state)
                for req in self.pending():
                    if time.time() - req.stat().st_mtime > self.cfg["max_request_age_seconds"]:
                        (req / "skipped.flag").write_text("too old")
                        continue
                    await self.process(req)
                self.housekeeping()
            except LedgerTampered:
                raise
            except Exception as e:
                log.exception("Loop error: %s", e)
            await asyncio.sleep(self.cfg["poll_seconds"])


# --------------------------------------------------------------------------------------------
def check(cfg: dict) -> bool:
    ok = True
    print("CLIs:")
    for name, spec in cfg["providers"].items():
        path = shutil.which(spec["bin"])
        state = "disabled" if not spec.get("enabled", True) else (path or "NOT FOUND")
        print(f"  {name:8s} {spec['bin']:8s} -> {state}")
        ok &= bool(path) or not spec.get("enabled", True)
    root = find_bridge_dir(cfg)
    print(f"MT5 bridge folder: {root or 'NOT FOUND (set bridge_dir in config.json)'}")
    print(f"State (points ledger): {cfg['state_dir']}")
    print(f"Web access: trades={cfg['web_access']['trades']} research={cfg['web_access']['research']}")
    print("Login status: run  codex login status  |  claude auth status  |  gemini (interactive)")
    return ok and root is not None


async def main():
    ap = argparse.ArgumentParser(description="MT5 <-> Codex / Claude Code / Gemini CLI learning bridge")
    ap.add_argument("--check", action="store_true", help="check CLIs and MT5 folder")
    ap.add_argument("--test", action="store_true", help="ask all AIs a test question and print the votes")
    ap.add_argument("--scores", action="store_true", help="print scoreboard and strategy library")
    ap.add_argument("--verify", action="store_true", help="verify the points ledger hash chain")
    ap.add_argument("--research-now", action="store_true", help="run today's daily research now and exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(HERE / "ai_bridge.log", encoding="utf-8")],
    )
    cfg = load_config()
    if args.check:
        sys.exit(0 if check(cfg) else 1)

    try:
        bridge = Bridge(cfg)
    except LedgerTampered as e:
        log.critical("POINTS LEDGER FAILED VERIFICATION: %s. Someone edited it - restore a backup of "
                     "state/ledger.jsonl or move it away to start fresh. Bridge stopped.", e)
        sys.exit(2)

    if args.verify:
        print(f"Ledger OK: {len(bridge.brain.ledger.entries)} entries, head {bridge.brain.ledger.last_hash[:16]}")
        return
    if args.scores:
        print("SCOREBOARD\n" + bridge.brain.scoreboard_text())
        print("\nSTRATEGIES\n" + bridge.brain.strategies_text())
        print("\nWATCHLIST:", bridge.brain.stats()["watchlist"])
        cr = bridge.brain.clean_rate()
        print(f"\nPASSIVITY: clean-move rate {'n/a' if cr is None else f'{cr:.0%}'} | HOLD penalty now "
              f"{bridge.brain.hold_penalty():.2f} | {bridge.brain.drought()} decisions since the last trade "
              f"(drought mode after {bridge.brain.cfg['drought_decisions']})")
        return
    if args.test:
        prompt = ("Connectivity test. Reply with one short sentence, then end with exactly:\n"
                  "DECISION: HOLD\nCONFIDENCE: 50\nSTOP_LOSS: 0\nTAKE_PROFIT: 0")
        with tempfile.TemporaryDirectory() as d:
            for name, (text, err) in (await bridge.ask_all(Path(d), prompt, [], False, 300)).items():
                print(f"{name:8s}: {parse_answer(text) if text else ('ERROR', err)}")
        return
    if args.research_now:
        bridge.root = find_bridge_dir(cfg)
        if not bridge.root:
            sys.exit("MT5 bridge folder not found")
        await bridge.research(dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))
        return
    try:
        await bridge.run()
    except LedgerTampered as e:
        log.critical("POINTS LEDGER FAILED VERIFICATION: %s. Bridge stopped.", e)
        sys.exit(2)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
