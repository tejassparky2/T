"""
AI TriVote bridge  -  MT5 EA  <->  ChatGPT / Claude / Gemini chat websites (no API keys)

How it works
------------
1. The MT5 EA writes a request folder into  <MT5 data folder>\\MQL5\\Files\\AIBridge\\<id>\\
       prompt.txt, request.txt, 1_<SYM>_M15.png, 2_..._H1.png, 3_..._H4.png, 4_..._D1.png, ready.flag
2. This script watches that folder. For every new request it opens a NEW chat in each of the
   three sites (in a real Chrome window where you are logged in), pastes the 4 chart images and the
   prompt, presses send, waits for the full answer and extracts:
       DECISION / CONFIDENCE / STOP_LOSS / TAKE_PROFIT
3. It writes  response.txt  (one line per AI) which the EA reads and turns into a 2-of-3 vote.

Usage
-----
    python ai_bridge.py --login      # first time: log in to ChatGPT, Claude and Gemini, then press Enter
    python ai_bridge.py              # normal run (leave it running next to MT5)
    python ai_bridge.py --test       # send a dummy prompt to all three, print the votes, exit
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

from playwright.async_api import BrowserContext, Page, async_playwright

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"

log = logging.getLogger("ai_bridge")

# --------------------------------------------------------------------------------------------
# Site definitions. These websites change their HTML from time to time - if one AI stops
# working, update the selectors in config.json ("providers" section overrides these defaults).
# Each entry is a list of CSS selectors tried in order.
# --------------------------------------------------------------------------------------------
DEFAULT_PROVIDERS: dict[str, dict] = {
    "chatgpt": {
        "enabled": True,
        "url": "https://chatgpt.com/",
        "input": ["#prompt-textarea", "div.ProseMirror[contenteditable='true']", "div[contenteditable='true']"],
        "file_input": ["input[type='file'][accept*='image']", "input[type='file']"],
        "send": ["button[data-testid='send-button']", "#composer-submit-button", "button[aria-label*='Send']"],
        "stop": ["button[data-testid='stop-button']", "button[aria-label*='Stop']"],
        "response": ["div[data-message-author-role='assistant']"],
        "upload_method": "file_input",
    },
    "claude": {
        "enabled": True,
        "url": "https://claude.ai/new",
        "input": ["div.ProseMirror[contenteditable='true']", "div[contenteditable='true']"],
        "file_input": ["input[data-testid='file-upload']", "input[type='file']"],
        "send": ["button[aria-label='Send message']", "button[aria-label*='Send']"],
        "stop": ["button[aria-label='Stop response']", "button[aria-label*='Stop']"],
        "response": ["div.font-claude-response", "div.font-claude-message", "div[data-is-streaming]"],
        "upload_method": "file_input",
    },
    "gemini": {
        "enabled": True,
        "url": "https://gemini.google.com/app",
        "input": ["rich-textarea div[contenteditable='true']", "div.ql-editor[contenteditable='true']",
                  "div[contenteditable='true']"],
        "file_input": ["input[type='file']"],
        "send": ["button[aria-label*='Send']", "button.send-button"],
        "stop": ["button[aria-label*='Stop']"],
        "response": ["message-content", "model-response"],
        "upload_method": "paste",
    },
}

DEFAULT_CONFIG = {
    # Full path to MT5:  File -> Open Data Folder -> MQL5\Files\AIBridge
    "bridge_dir": r"C:\Users\Administrator\AppData\Roaming\MetaQuotes\Terminal\YOUR_TERMINAL_ID\MQL5\Files\AIBridge",
    # Chrome profile used by the bridge (keeps you logged in between restarts)
    "browser_profile_dir": str(HERE / "chrome_profile"),
    # "chrome" = installed Google Chrome (recommended), "msedge" = Edge, "" = Playwright Chromium
    "browser_channel": "chrome",
    # Optional: attach to a Chrome you started yourself with --remote-debugging-port=9222
    # e.g. "http://127.0.0.1:9222". Leave empty to let the bridge start Chrome.
    "cdp_url": "",
    "poll_seconds": 2,
    "upload_wait_seconds": 6,
    "answer_timeout_seconds": 300,
    "answer_stable_seconds": 6,
    "max_request_age_seconds": 900,
    "providers": {},
}

DECISION_RE = re.compile(r"DECISION\s*[:\-]\s*\**\s*(BUY|SELL|HOLD)", re.I)
CONF_RE = re.compile(r"CONFIDENCE\s*[:\-]\s*\**\s*(\d{1,3})", re.I)
SL_RE = re.compile(r"STOP[_\s]*LOSS\s*[:\-]\s*\**\s*([0-9]+(?:[.,][0-9]+)?)", re.I)
TP_RE = re.compile(r"TAKE[_\s]*PROFIT\s*[:\-]\s*\**\s*([0-9]+(?:[.,][0-9]+)?)", re.I)


# --------------------------------------------------------------------------------------------
def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    providers = json.loads(json.dumps(DEFAULT_PROVIDERS))
    for name, override in (cfg.get("providers") or {}).items():
        providers.setdefault(name, {}).update(override)
    cfg["providers"] = providers
    return cfg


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
class ChatSite:
    """Drives one chat website in its own browser tab."""

    def __init__(self, name: str, spec: dict, page: Page, cfg: dict):
        self.name, self.spec, self.page, self.cfg = name, spec, page, cfg

    async def _first(self, key: str, timeout: float = 30, visible: bool = True):
        """Return the first selector of spec[key] that matches, waiting up to timeout seconds."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for sel in self.spec[key]:
                loc = self.page.locator(sel)
                try:
                    if await loc.count() > 0:
                        if not visible or await loc.first.is_visible():
                            return sel
                except Exception:
                    pass
            await asyncio.sleep(0.5)
        return None

    async def _any_visible(self, key: str) -> bool:
        for sel in self.spec.get(key, []):
            try:
                loc = self.page.locator(sel)
                if await loc.count() > 0 and await loc.first.is_visible():
                    return True
            except Exception:
                pass
        return False

    async def _responses(self) -> list[str]:
        for sel in self.spec["response"]:
            loc = self.page.locator(sel)
            n = await loc.count()
            if n:
                return [await loc.nth(i).inner_text() for i in range(n)]
        return []

    # ---- image upload -------------------------------------------------------------------
    async def _upload_file_input(self, images: list[Path]) -> bool:
        sel = await self._first("file_input", timeout=5, visible=False)
        if not sel:
            return False
        try:
            await self.page.locator(sel).first.set_input_files([str(p) for p in images])
            return True
        except Exception as e:
            log.debug("%s file_input failed: %s", self.name, e)
            return False

    async def _upload_paste(self, input_sel: str, images: list[Path]) -> bool:
        files = [{"name": p.name, "b64": base64.b64encode(p.read_bytes()).decode()} for p in images]
        js = """
        ([sel, files]) => {
          const el = document.querySelector(sel);
          if (!el) return false;
          el.focus();
          const dt = new DataTransfer();
          for (const f of files) {
            const bin = atob(f.b64); const arr = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
            dt.items.add(new File([arr], f.name, {type: 'image/png'}));
          }
          el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
          return true;
        }"""
        try:
            return bool(await self.page.evaluate(js, [input_sel, files]))
        except Exception as e:
            log.debug("%s paste upload failed: %s", self.name, e)
            return False

    async def _upload_drop(self, input_sel: str, images: list[Path]) -> bool:
        files = [{"name": p.name, "b64": base64.b64encode(p.read_bytes()).decode()} for p in images]
        js = """
        ([sel, files]) => {
          const el = document.querySelector(sel);
          if (!el) return false;
          const dt = new DataTransfer();
          for (const f of files) {
            const bin = atob(f.b64); const arr = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
            dt.items.add(new File([arr], f.name, {type: 'image/png'}));
          }
          for (const t of ['dragenter', 'dragover', 'drop'])
            el.dispatchEvent(new DragEvent(t, {dataTransfer: dt, bubbles: true, cancelable: true}));
          return true;
        }"""
        try:
            return bool(await self.page.evaluate(js, [input_sel, files]))
        except Exception:
            return False

    # ---- text entry ---------------------------------------------------------------------
    async def _type_prompt(self, input_sel: str, prompt: str):
        box = self.page.locator(input_sel).first
        await box.click()
        js = """
        ([sel, text]) => {
          const el = document.querySelector(sel);
          el.focus();
          const dt = new DataTransfer();
          dt.setData('text/plain', text);
          el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
        }"""
        await self.page.evaluate(js, [input_sel, prompt])
        await asyncio.sleep(1)
        current = (await box.inner_text()).strip()
        if len(current) < min(50, len(prompt) // 2):
            # paste was ignored by the editor -> fall back to typing it in one go
            await box.click()
            await self.page.keyboard.insert_text(prompt)
            await asyncio.sleep(1)

    async def _send(self, input_sel: str):
        # wait until the send button is enabled (image uploads finished)
        deadline = time.time() + 90
        while time.time() < deadline:
            for sel in self.spec["send"]:
                btn = self.page.locator(sel)
                try:
                    if await btn.count() and await btn.first.is_visible() and await btn.first.is_enabled():
                        await btn.first.click()
                        return
                except Exception:
                    pass
            await asyncio.sleep(1)
        log.warning("%s: send button not found/enabled, pressing Enter", self.name)
        await self.page.locator(input_sel).first.press("Enter")

    # ---- main entry ---------------------------------------------------------------------
    async def ask(self, prompt: str, images: list[Path]) -> str:
        await self.page.bring_to_front()
        await self.page.goto(self.spec["url"], wait_until="domcontentloaded")
        input_sel = await self._first("input", timeout=60)
        if not input_sel:
            raise RuntimeError(f"{self.name}: chat box not found - are you logged in? (run --login)")

        before = len(await self._responses())

        if images:
            ok = False
            order = ["file_input", "paste", "drop"] if self.spec.get("upload_method") != "paste" \
                else ["paste", "file_input", "drop"]
            for method in order:
                if method == "file_input":
                    ok = await self._upload_file_input(images)
                elif method == "paste":
                    ok = await self._upload_paste(input_sel, images)
                else:
                    ok = await self._upload_drop(input_sel, images)
                if ok:
                    log.info("%s: %d images attached via %s", self.name, len(images), method)
                    break
            if not ok:
                log.warning("%s: could not attach images, sending text only", self.name)
            await asyncio.sleep(self.cfg["upload_wait_seconds"])

        await self._type_prompt(input_sel, prompt)
        await self._send(input_sel)
        log.info("%s: prompt sent, waiting for answer...", self.name)

        # wait for a complete answer: new response element, no stop button, text stable
        deadline = time.time() + self.cfg["answer_timeout_seconds"]
        last_text, stable_since = "", time.time()
        while time.time() < deadline:
            await asyncio.sleep(2)
            resp = await self._responses()
            if len(resp) <= before:
                continue
            text = resp[-1].strip()
            if text != last_text:
                last_text, stable_since = text, time.time()
                continue
            generating = await self._any_visible("stop")
            if text and not generating and time.time() - stable_since >= self.cfg["answer_stable_seconds"]:
                return text
        if last_text:
            log.warning("%s: answer timeout, using partial text", self.name)
            return last_text
        raise RuntimeError(f"{self.name}: no answer within timeout")


# --------------------------------------------------------------------------------------------
class Bridge:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.sites: dict[str, ChatSite] = {}
        self.ctx: BrowserContext | None = None
        self._pw = None

    async def start(self):
        self._pw = await async_playwright().start()
        if self.cfg.get("cdp_url"):
            browser = await self._pw.chromium.connect_over_cdp(self.cfg["cdp_url"])
            self.ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        else:
            kwargs = dict(
                user_data_dir=self.cfg["browser_profile_dir"],
                headless=False,
                no_viewport=True,
                args=["--start-maximized", "--disable-blink-features=AutomationControlled",
                      "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                      "--disable-backgrounding-occluded-windows"],
                ignore_default_args=["--enable-automation"],
            )
            if self.cfg.get("browser_channel"):
                kwargs["channel"] = self.cfg["browser_channel"]
            self.ctx = await self._pw.chromium.launch_persistent_context(**kwargs)

        for name, spec in self.cfg["providers"].items():
            if not spec.get("enabled", True):
                continue
            page = await self.ctx.new_page()
            self.sites[name] = ChatSite(name, spec, page, self.cfg)
        # close the blank start tab if any
        for p in self.ctx.pages:
            if p.url in ("about:blank", "chrome://newtab/") and p not in [s.page for s in self.sites.values()]:
                await p.close()

    async def stop(self):
        try:
            if self.ctx:
                await self.ctx.close()
        finally:
            if self._pw:
                await self._pw.stop()

    async def login(self):
        for s in self.sites.values():
            await s.page.goto(s.spec["url"])
        print("\nLog in to ChatGPT, Claude and Gemini in the opened Chrome tabs.")
        print("When all three show an empty chat box, come back here and press Enter.")
        await asyncio.get_event_loop().run_in_executor(None, input)

    async def ask_all(self, prompt: str, images: list[Path]) -> dict[str, tuple[str, str]]:
        """Returns {name: (raw_answer, error)} - asks all AIs in parallel."""
        async def one(name, site):
            try:
                return name, (await site.ask(prompt, images), "")
            except Exception as e:
                log.error("%s failed: %s", name, e)
                return name, ("", str(e))
        results = await asyncio.gather(*(one(n, s) for n, s in self.sites.items()))
        return dict(results)

    # ---- request processing -------------------------------------------------------------
    async def process(self, req: Path):
        meta = {}
        for line in (req / "request.txt").read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta[k.strip()] = v.strip()
        prompt = (req / "prompt.txt").read_text(encoding="utf-8-sig", errors="ignore")
        images = [req / n for n in meta.get("images", "").split(",") if n and (req / n).exists()]
        log.info("=== Request %s  (%d charts) ===", req.name, len(images))

        (req / "processing.flag").write_text("1")
        answers = await self.ask_all(prompt, images)

        lines = []
        for name, (text, err) in answers.items():
            (req / f"answer_{name}.txt").write_text(text or f"ERROR: {err}", encoding="utf-8")
            dec, conf, sl, tp = parse_answer(text) if text else ("ERROR", 0, 0.0, 0.0)
            log.info("  %-8s -> %-5s conf %3d  SL %s  TP %s", name, dec, conf, sl, tp)
            lines.append(f"{name}={dec}|{conf}|{sl}|{tp}")

        tmp = req / "response.tmp"
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, req / "response.txt")  # atomic: EA never reads a half-written file

    def pending(self) -> list[Path]:
        root = Path(self.cfg["bridge_dir"])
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
        root = Path(self.cfg["bridge_dir"])
        log.info("Watching %s", root)
        if not root.exists():
            log.warning("Bridge folder does not exist yet - it is created when the EA sends its first request.")
        while True:
            try:
                reqs = self.pending()
                if reqs:
                    # only the newest request matters; mark older ones as skipped
                    for old in reqs[:-1]:
                        (old / "skipped.flag").write_text("superseded")
                    req = reqs[-1]
                    age = time.time() - req.stat().st_mtime
                    if age > self.cfg["max_request_age_seconds"]:
                        (req / "skipped.flag").write_text("too old")
                    else:
                        await self.process(req)
            except Exception as e:
                log.exception("Loop error: %s", e)
            await asyncio.sleep(self.cfg["poll_seconds"])


# --------------------------------------------------------------------------------------------
async def main():
    ap = argparse.ArgumentParser(description="MT5 <-> ChatGPT/Claude/Gemini browser bridge")
    ap.add_argument("--login", action="store_true", help="open the 3 sites so you can log in")
    ap.add_argument("--test", action="store_true", help="send a test prompt and print the votes")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(HERE / "ai_bridge.log", encoding="utf-8")],
    )
    cfg = load_config()
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps({k: v for k, v in DEFAULT_CONFIG.items() if k != "providers"},
                                          indent=2), encoding="utf-8")
        log.info("Created %s - edit bridge_dir to point at your MT5 MQL5\\Files\\AIBridge folder.", CONFIG_PATH)

    bridge = Bridge(cfg)
    await bridge.start()
    try:
        if args.login:
            await bridge.login()
        elif args.test:
            prompt = ("This is a connectivity test from a trading bot. Reply with one short sentence, then end with:\n"
                      "DECISION: HOLD\nCONFIDENCE: 50\nSTOP_LOSS: 0\nTAKE_PROFIT: 0")
            for name, (text, err) in (await bridge.ask_all(prompt, [])).items():
                print(f"{name:8s}: {parse_answer(text) if text else ('ERROR', err)}")
        else:
            await bridge.run()
    finally:
        await bridge.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
