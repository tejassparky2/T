"""
Lightweight alerting for AI TriVote v3 (Telegram Bot API / Discord / generic JSON webhook).
Pure Python stdlib — zero external dependencies, never raises into the trading loop.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("ai_bridge.alerts")


class Alerter:
    """Rate-limited asynchronous-safe webhook/Telegram alerter."""

    def __init__(self, cfg: dict | None = None):
        c = cfg or {}
        self.enabled: bool = bool(c.get("enabled", False))
        self.min_interval_sec: float = float(c.get("min_interval_sec", 60.0))
        self.telegram_token: str = c.get("telegram_bot_token") or os.environ.get("TRIVOTE_TELEGRAM_TOKEN", "")
        self.telegram_chat_id: str = str(c.get("telegram_chat_id") or os.environ.get("TRIVOTE_TELEGRAM_CHAT_ID", ""))
        self.webhook_url: str = c.get("webhook_url") or os.environ.get("TRIVOTE_WEBHOOK_URL", "")
        self.timeout_sec: float = float(c.get("timeout_sec", 8.0))
        self._last_sent: dict[str, float] = {}

    def _can_send(self, key: str) -> bool:
        if not self.enabled:
            return False
        now = time.monotonic()
        if now - self._last_sent.get(key, 0.0) < self.min_interval_sec:
            return False
        self._last_sent[key] = now
        return True

    def send(self, title: str, body: str, level: str = "INFO", dedup_key: str | None = None) -> bool:
        """Send an alert synchronously (safe to call via asyncio.to_thread). Never raises."""
        key = dedup_key or f"{level}:{title}"
        if not self._can_send(key):
            return False
        text = f"[TriVote {level}] {title}\n{body}".strip()[:3800]
        sent = False
        if self.telegram_token and self.telegram_chat_id:
            url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
            sent |= self._post_json(url, {"chat_id": self.telegram_chat_id, "text": text})
        if self.webhook_url:
            payload: dict[str, Any] = {"content": text, "text": text, "level": level, "title": title, "body": body}
            sent |= self._post_json(self.webhook_url, payload)
        return sent

    def _post_json(self, url: str, payload: dict[str, Any]) -> bool:
        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json", "User-Agent": "AI-TriVote-v3/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return 200 <= resp.status < 300
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("Alert delivery failed (%s): %s", url[:40], exc)
            return False
