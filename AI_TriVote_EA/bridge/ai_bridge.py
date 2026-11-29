"""
AI TriVote bridge  -  MT5 EA  <->  Codex CLI (ChatGPT) / Claude Code (Claude) / Gemini CLI (Gemini)

No API keys and no browser: each AI is asked through its official command-line tool, logged in
with your normal ChatGPT / Claude / Google account (same subscription as the chat apps).

How it works
------------
1. The MT5 EA writes a request folder into  <MT5 data folder>/MQL5/Files/AIBridge/<id>/
       prompt.txt, request.txt, 1_<SYM>_M15.png, 2_..._H1.png, 3_..._H4.png, 4_..._D1.png, ready.flag
2. This script watches that folder and, for each new request, runs the three CLIs in parallel
   (each one a fresh conversation) with the 4 chart images + the prompt.
3. It extracts DECISION / CONFIDENCE / STOP_LOSS / TAKE_PROFIT from each answer and writes
   response.txt (one line per AI). The EA reads it and trades on a 2-of-3 vote.

Usage
-----
    python3 ai_bridge.py --check     # are the 3 CLIs installed?  is the MT5 folder found?
    python3 ai_bridge.py --test      # ask all 3 a tiny test question, print their votes
    python3 ai_bridge.py             # normal run (leave it running next to MT5)

Only the Python standard library is used (Python 3.9+).
"""

from __future__ import annotations

import argparse
import asyncio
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

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
log = logging.getLogger("ai_bridge")

DEFAULT_CONFIG: dict = {
    # Full path to <MT5 data folder>/MQL5/Files/AIBridge.  Leave "" to auto-detect
    # (searches the Wine prefix ~/.mt5 on Linux, %APPDATA%\MetaQuotes on Windows).
    "bridge_dir": "",
    "poll_seconds": 2,
    "answer_timeout_seconds": 300,
    "max_request_age_seconds": 900,
    "providers": {
        "chatgpt": {
            "enabled": True,
            "bin": "codex",            # full path if it is not on PATH
            "model": "",               # "" = Codex default (its strongest model)
            "extra_args": ["-c", "model_reasoning_effort=\"high\""],
        },
        "claude": {
            "enabled": True,
            "bin": "claude",
            "model": "opus",           # alias for the latest Opus model
            "extra_args": [],
        },
        "gemini": {
            "enabled": True,
            "bin": "gemini",
            "model": "",               # "" = Gemini CLI default; see `gemini --list-models`
            "extra_args": [],
        },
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
    # prefer a terminal that already has an AIBridge folder (= the EA has run there)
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


# --------------------------------------------------------------------------------------------
# One builder per CLI: returns (argv, stdin_text, file_to_read_answer_from_or_None)
# --------------------------------------------------------------------------------------------
NO_TOOLS_NOTE = ("You are answering a trading bot. Do not run commands, do not edit files and do not "
                 "browse; just analyse and answer.\n\n")


def build_codex(spec: dict, workdir: Path, prompt: str, images: list[Path]):
    out = workdir / "_codex_last.txt"
    argv = [spec["bin"], "exec", "--skip-git-repo-check", "--ephemeral",
            "--sandbox", "read-only", "--color", "never",
            "-C", str(workdir), "-o", str(out)]
    if spec.get("model"):
        argv += ["-m", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    argv += [f"--image={p}" for p in images]
    # no positional prompt -> codex reads it from stdin
    head = NO_TOOLS_NOTE + ("The 4 chart screenshots are attached to this message.\n\n" if images else "")
    return argv, head + prompt, out


def build_claude(spec: dict, workdir: Path, prompt: str, images: list[Path]):
    argv = [spec["bin"], "-p", "--output-format", "text", "--no-session-persistence",
            "--tools", "Read", "--allowedTools", "Read", "--permission-mode", "dontAsk"]
    if spec.get("model"):
        argv += ["--model", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    head = ""
    if images:
        head = ("First use the Read tool to look at these 4 chart screenshot files (they are images):\n"
                + "\n".join(f"  {p}" for p in images)
                + "\nDo not use any other tool.\n\n")
    return argv, head + prompt, None


def build_gemini(spec: dict, workdir: Path, prompt: str, images: list[Path]):
    head = NO_TOOLS_NOTE
    if images:
        # @file references are expanded by Gemini CLI (files must be inside the working directory)
        head += "Chart screenshots: " + " ".join(f"@{p.name}" for p in images) + "\n\n"
    argv = [spec["bin"], "--skip-trust", "--output-format", "text"]
    if spec.get("model"):
        argv += ["-m", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    argv += ["-p", head + prompt]
    return argv, "", None


BUILDERS = {"chatgpt": build_codex, "claude": build_claude, "gemini": build_gemini}


async def run_cli(name: str, spec: dict, workdir: Path, prompt: str, images: list[Path], timeout: int) -> str:
    builder = BUILDERS[spec.get("type", name)]
    argv, stdin_text, out_file = builder(spec, workdir, prompt, images)
    exe = shutil.which(argv[0]) or argv[0]
    argv[0] = exe
    log.info("%s: asking...", name)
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
    if proc.returncode != 0 and "DECISION" not in text.upper():
        msg = ANSI_RE.sub("", err.decode("utf-8", errors="ignore")).strip()[-600:]
        raise RuntimeError(f"exit code {proc.returncode}: {msg or text[-600:]}")
    return text


# --------------------------------------------------------------------------------------------
class Bridge:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.providers = {n: s for n, s in cfg["providers"].items() if s.get("enabled", True)}

    async def ask_all(self, workdir: Path, prompt: str, images: list[Path]) -> dict[str, tuple[str, str]]:
        async def one(name, spec):
            try:
                return name, (await run_cli(name, spec, workdir, prompt, images,
                                            self.cfg["answer_timeout_seconds"]), "")
            except Exception as e:
                log.error("%s failed: %s", name, e)
                return name, ("", str(e))
        return dict(await asyncio.gather(*(one(n, s) for n, s in self.providers.items())))

    async def process(self, req: Path):
        meta = {}
        for line in (req / "request.txt").read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta[k.strip()] = v.strip()
        prompt = (req / "prompt.txt").read_text(encoding="utf-8-sig", errors="ignore")
        images = [(req / n).resolve() for n in meta.get("images", "").split(",") if n and (req / n).exists()]
        log.info("=== Request %s  (%d charts) ===", req.name, len(images))

        (req / "processing.flag").write_text("1")
        answers = await self.ask_all(req.resolve(), prompt, images)

        lines = []
        for name, (text, err) in answers.items():
            (req / f"answer_{name}.txt").write_text(text or f"ERROR: {err}", encoding="utf-8")
            dec, conf, sl, tp = parse_answer(text) if text else ("ERROR", 0, 0.0, 0.0)
            log.info("  %-8s -> %-5s conf %3d  SL %s  TP %s", name, dec, conf, sl, tp)
            lines.append(f"{name}={dec}|{conf}|{sl}|{tp}")

        tmp = req / "response.tmp"
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, req / "response.txt")  # atomic: the EA never reads a half-written file

    @staticmethod
    def pending(root: Path) -> list[Path]:
        if not root.exists():
            return []
        out = []
        for d in root.iterdir():
            if not d.is_dir() or not (d / "ready.flag").exists():
                continue
            if any((d / f).exists() for f in ("response.txt", "expired.flag", "skipped.flag", "processing.flag")):
                continue
            out.append(d)
        return sorted(out, key=lambda p: p.stat().st_mtime)

    async def run(self):
        root = None
        while True:
            try:
                if root is None:
                    root = find_bridge_dir(self.cfg)
                    if root is None:
                        log.warning("MT5 data folder not found yet - set bridge_dir in config.json")
                        await asyncio.sleep(30)
                        continue
                    log.info("Watching %s  (AIs: %s)", root, ", ".join(self.providers))
                reqs = self.pending(root)
                if reqs:
                    for old in reqs[:-1]:  # only the newest request matters
                        (old / "skipped.flag").write_text("superseded")
                    req = reqs[-1]
                    if time.time() - req.stat().st_mtime > self.cfg["max_request_age_seconds"]:
                        (req / "skipped.flag").write_text("too old")
                    else:
                        await self.process(req)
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
    print("Login status: run  codex login status  |  claude auth status  |  gemini (interactive)")
    return ok and root is not None


async def main():
    ap = argparse.ArgumentParser(description="MT5 <-> Codex / Claude Code / Gemini CLI bridge")
    ap.add_argument("--check", action="store_true", help="check CLIs and MT5 folder")
    ap.add_argument("--test", action="store_true", help="ask all AIs a test question and print the votes")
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

    bridge = Bridge(cfg)
    if args.test:
        prompt = ("Connectivity test. Reply with one short sentence, then end with exactly:\n"
                  "DECISION: HOLD\nCONFIDENCE: 50\nSTOP_LOSS: 0\nTAKE_PROFIT: 0")
        with tempfile.TemporaryDirectory() as d:
            for name, (text, err) in (await bridge.ask_all(Path(d), prompt, [])).items():
                print(f"{name:8s}: {parse_answer(text) if text else ('ERROR', err)}")
        return
    await bridge.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
