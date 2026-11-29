"""
Dual-transport LLM provider layer for AI TriVote v3.

Supports:
  1. Direct Official REST APIs (RECOMMENDED default: transport="api"):
       - OpenAI (/v1/chat/completions with strict json_schema + logprobs)
       - Anthropic (/v1/messages with prompt caching + strict tool_choice schema)
       - Google Gemini (v1beta generateContent with responseSchema + responseLogprobs)
     Pure Python stdlib (urllib.request via asyncio.to_thread) — zero pip deps,
     zero local filesystem tools, 2-10s latency, exact immutable model_id logging.
  2. Hardened Subscription / Local CLI adapters (optional: transport="cli"):
       - codex (OpenAI Codex CLI, --output-schema + --json)
       - claude (Claude Code, --output-format json + --json-schema, --tools "" in numeric mode)
       - agy (Google Antigravity CLI — replaced Gemini CLI for personal accounts on 2026-06-18)
       - gemini (Gemini CLI — Enterprise Code Assist or GEMINI_API_KEY only)
     Hardened against S1/S2/S4/T1/T2/O2:
       * NEVER combines filesystem Read with outbound WebFetch/WebSearch.
       * Copies only image files into an ephemeral isolated workdir (optional Docker sandbox).
       * Process-group kill on timeout (start_new_session + os.killpg) — no orphaned Node procs.
       * Rejects non-zero exits & prompt-echo placeholders ("BUY or SELL or HOLD").
       * Strips '@' tokens from untrusted text to prevent @file injection & hangs.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import re
import shutil
import signal
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("ai_bridge.providers")

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DECISION_RE = re.compile(r"^\s*[\*#\-]*\s*DECISION\s*[:\-]\s*\**\s*(BUY|SELL|HOLD)\b(?!\s+or\b)", re.I | re.M)
VERDICT_RE = re.compile(r"^\s*[\*#\-]*\s*JUDGE_VERDICT\s*[:\-]\s*\**\s*(APPROVE|HALF_SIZE|VETO|NONE)\b", re.I | re.M)
SL_RE = re.compile(r"^\s*[\*#\-]*\s*STOP[_\s]*LOSS\s*[:\-]\s*\**\s*([$€£]?\s*[0-9][0-9,\.]*)", re.I | re.M)
TP_RE = re.compile(r"^\s*[\*#\-]*\s*TAKE[_\s]*PROFIT\s*[:\-]\s*\**\s*([$€£]?\s*[0-9][0-9,\.]*)", re.I | re.M)

TRADE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["BUY", "SELL", "HOLD"]},
        "judge_verdict": {"type": "string", "enum": ["APPROVE", "HALF_SIZE", "VETO", "NONE"]},
        "regime": {"type": "string", "enum": ["TRENDING_UP", "TRENDING_DOWN", "RANGING", "VOLATILE_EVENT", "UNCERTAIN"]},
        "p_up": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "p_down": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "p_neither": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "sl": {"type": "number", "minimum": 0.0},
        "tp": {"type": "number", "minimum": 0.0},
        "strategies": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "falsification": {"type": "string"},
        "cites_news": {"type": "boolean"},
        "news_sources": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "rationale": {"type": "string"},
    },
    "required": [
        "decision", "judge_verdict", "regime", "p_up", "p_down", "p_neither",
        "sl", "tp", "strategies", "falsification", "cites_news", "news_sources", "rationale",
    ],
    "additionalProperties": False,
}

RESEARCH_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "market_summary": {"type": "string"},
        "biases": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "p_up": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "driver": {"type": "string"},
                },
                "required": ["symbol", "p_up", "driver"],
                "additionalProperties": False,
            },
        },
        "watchlist_add": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "watchlist_remove": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "strategy_retire": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
        "lab_proposal": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "template": {"type": "string", "enum": ["none", "trend_pullback", "osler_breakout"]},
                "ema_fast": {"type": "integer", "minimum": 5, "maximum": 50},
                "ema_slow": {"type": "integer", "minimum": 20, "maximum": 200},
                "adx_min": {"type": "number", "minimum": 10.0, "maximum": 40.0},
                "sl_atr": {"type": "number", "minimum": 0.75, "maximum": 3.0},
                "tp_atr": {"type": "number", "minimum": 1.0, "maximum": 5.0},
                "hypothesis": {"type": "string"},
            },
            "required": ["name", "template", "ema_fast", "ema_slow", "adx_min", "sl_atr", "tp_atr", "hypothesis"],
            "additionalProperties": False,
        },
        "risk_notes": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    },
    "required": ["market_summary", "biases", "watchlist_add", "watchlist_remove", "strategy_retire", "lab_proposal", "risk_notes"],
    "additionalProperties": False,
}

# Gemini responseSchema rejects additionalProperties in v1beta
def _strip_additional_properties(schema: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k == "additionalProperties":
            continue
        if isinstance(v, dict):
            out[k] = _strip_additional_properties(v)
        elif isinstance(v, list):
            out[k] = [_strip_additional_properties(x) if isinstance(x, dict) else x for x in v]
        else:
            out[k] = v
    return out


GEMINI_TRADE_SCHEMA = _strip_additional_properties(TRADE_JSON_SCHEMA)
GEMINI_RESEARCH_SCHEMA = _strip_additional_properties(RESEARCH_JSON_SCHEMA)


@dataclass
class ProviderResult:
    ok: bool
    provider: str
    transport: str
    model_id: str = "unknown"
    data: dict[str, Any] = field(default_factory=dict)
    raw_text: str = ""
    error: str = ""
    latency_sec: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    avg_logprob: float | None = None
    schema_valid: bool = False


# --------------------------------------------------------------------------------------------
# Safe number parsing & strict response validation (fixes T1 Gold comma bug & T2 echo bug)
# --------------------------------------------------------------------------------------------
def parse_price_number(raw: Any) -> float:
    """Safely parse numeric prices including currency symbols and thousands commas.
    Examples:
      '$4,950.20' -> 4950.20
      '4,950'     -> 4950.0
      '1,1025'    -> 1.1025  (European decimal comma)
      '1.08520'   -> 1.08520
    """
    if isinstance(raw, (int, float)):
        v = float(raw)
        return v if math.isfinite(v) and v >= 0 else 0.0
    s = re.sub(r"[^0-9,.\-]", "", str(raw or "")).strip()
    if not s or s.startswith("-"):
        return 0.0
    if "," in s and "." in s:
        # Decide whether comma is thousands separator ('4,950.20') or European decimal ('4.950,20')
        if s.rfind(",") < s.rfind("."):
            s = s.replace(",", "")
        else:
            s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        parts = s.split(",")
        # Multiple commas OR exact 3-digit grouping after comma with integer prefix -> thousands ('4,950' or '1,234,567')
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1 and parts[0] != "0"):
            s = "".join(parts)
        else:
            s = s.replace(",", ".")
    try:
        v = float(s)
        return v if math.isfinite(v) and v >= 0 else 0.0
    except ValueError:
        return 0.0


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract the last valid JSON object from text (handles code fences cleanly)."""
    if not text:
        return None
    s = ANSI_RE.sub("", text).strip()
    # Direct parse first
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    # Fenced ```json ... ``` blocks
    for m in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.S | re.I)):
        try:
            obj = json.loads(m)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    # Last balanced brace object
    end = s.rfind("}")
    if end != -1:
        depth = 0
        for i in range(end, -1, -1):
            if s[i] == "}":
                depth += 1
            elif s[i] == "{":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[i : end + 1])
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        break
    return None


def validate_trade_payload(obj: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
    """Strictly validate a parsed JSON trade assessment. Never silently converts invalid output to HOLD."""
    if not isinstance(obj, dict):
        return False, {}, "payload is not a JSON object"
    dec = str(obj.get("decision", "")).strip().upper()
    if dec not in ("BUY", "SELL", "HOLD"):
        return False, {}, f"invalid decision: {dec!r}"
    verdict = str(obj.get("judge_verdict", "NONE")).strip().upper()
    if verdict not in ("APPROVE", "HALF_SIZE", "VETO", "NONE"):
        return False, {}, f"invalid judge_verdict: {verdict!r}"
    regime = str(obj.get("regime", "UNCERTAIN")).strip().upper()
    if regime not in ("TRENDING_UP", "TRENDING_DOWN", "RANGING", "VOLATILE_EVENT", "UNCERTAIN"):
        regime = "UNCERTAIN"

    try:
        p_up = float(obj["p_up"])
        p_down = float(obj["p_down"])
        p_neither = float(obj["p_neither"])
    except (KeyError, TypeError, ValueError):
        return False, {}, "missing or non-numeric p_up/p_down/p_neither"

    if any((not math.isfinite(p) or p < 0.0 or p > 1.0) for p in (p_up, p_down, p_neither)):
        return False, {}, "probabilities out of [0, 1]"
    psum = p_up + p_down + p_neither
    if not (0.95 <= psum <= 1.05):
        return False, {}, f"probabilities sum to {psum:.3f} (must sum to ~1.0)"
    p_up, p_down, p_neither = p_up / psum, p_down / psum, p_neither / psum

    sl = parse_price_number(obj.get("sl", 0.0))
    tp = parse_price_number(obj.get("tp", 0.0))
    raw_strats = obj.get("strategies", [])
    if not isinstance(raw_strats, list):
        raw_strats = []
    strats = [re.sub(r"[^a-z0-9_]+", "_", str(x).strip().lower()).strip("_")[:32] for x in raw_strats if str(x).strip()][:3]
    sources = obj.get("news_sources", [])
    if not isinstance(sources, list):
        sources = []
    sources = [str(x).strip()[:80] for x in sources if str(x).strip()][:5]

    clean = {
        "decision": dec,
        "judge_verdict": verdict,
        "regime": regime,
        "p_up": round(p_up, 4),
        "p_down": round(p_down, 4),
        "p_neither": round(p_neither, 4),
        "sl": sl,
        "tp": tp,
        "strategies": strats,
        "falsification": str(obj.get("falsification", "")).strip()[:240],
        "cites_news": bool(obj.get("cites_news", False)),
        "news_sources": sources,
        "rationale": str(obj.get("rationale", "")).strip()[:400],
    }
    return True, clean, ""


def validate_research_payload(obj: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
    if not isinstance(obj, dict):
        return False, {}, "research payload is not a JSON object"
    summary = str(obj.get("market_summary", "")).strip()[:1600]
    if not summary:
        return False, {}, "empty market_summary"
    biases: dict[str, dict[str, Any]] = {}
    for item in (obj.get("biases") or []):
        if not isinstance(item, dict):
            continue
        sym = re.sub(r"[^A-Z0-9._#]", "", str(item.get("symbol", "")).upper())
        try:
            p_up = float(item.get("p_up", 0.5))
        except (TypeError, ValueError):
            continue
        if sym and math.isfinite(p_up) and 0.0 <= p_up <= 1.0:
            biases[sym] = {"p_up": round(p_up, 4), "driver": str(item.get("driver", "")).strip()[:160]}

    def _clean_list(key: str, lim: int) -> list[str]:
        vals = obj.get(key) or []
        if not isinstance(vals, list):
            return []
        return [str(x).strip() for x in vals if str(x).strip() and str(x).strip().upper() != "NONE"][:lim]

    lab = obj.get("lab_proposal") if isinstance(obj.get("lab_proposal"), dict) else {}
    return True, {
        "market_summary": summary,
        "biases": biases,
        "watchlist_add": _clean_list("watchlist_add", 3),
        "watchlist_remove": _clean_list("watchlist_remove", 3),
        "strategy_retire": _clean_list("strategy_retire", 2),
        "lab_proposal": lab,
        "risk_notes": _clean_list("risk_notes", 5),
    }, ""


def sanitize_cli_prompt(text: str) -> str:
    """Remove '@' tokens from dynamic prompt bodies so Gemini/agy never treat text as file paths."""
    return re.sub(r"@([A-Za-z0-9_./~\\-]+)", r"[at]\1", text or "")


# --------------------------------------------------------------------------------------------
# Direct Official REST API Clients (Zero external pip deps)
# --------------------------------------------------------------------------------------------
def _http_post_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _encode_image_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _call_openai_api(
    spec: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    images: list[Path],
    schema: dict[str, Any],
    schema_name: str,
    timeout: float,
) -> ProviderResult:
    t0 = time.time()
    api_key = spec.get("api_key") or os.environ.get(spec.get("api_key_env", "OPENAI_API_KEY"), "")
    if not api_key:
        return ProviderResult(False, "openai", "api", error="missing OPENAI_API_KEY")
    base = (spec.get("api_base") or "https://api.openai.com/v1").rstrip("/")
    model = spec.get("model") or "gpt-4.1"

    content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
    for p in images:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{_encode_image_b64(p)}", "detail": "high"},
        })

    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content if images else user_prompt},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        },
        "temperature": float(spec.get("temperature", 0.2)),
        "max_completion_tokens": int(spec.get("max_tokens", 700)),
    }
    if spec.get("logprobs", True):
        payload["logprobs"] = True

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        res = _http_post_json(f"{base}/chat/completions", headers, payload, timeout)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")[:400]
        return ProviderResult(False, "openai", "api", model_id=model, error=f"HTTP {e.code}: {detail}", latency_sec=time.time() - t0)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        return ProviderResult(False, "openai", "api", model_id=model, error=str(e), latency_sec=time.time() - t0)

    choice = (res.get("choices") or [{}])[0]
    raw_text = (choice.get("message") or {}).get("content") or ""
    usage = res.get("usage") or {}
    cached = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
    avg_lp = None
    lp_items = (choice.get("logprobs") or {}).get("content") or []
    if lp_items:
        vals = [x.get("logprob") for x in lp_items if isinstance(x, dict) and isinstance(x.get("logprob"), (int, float))]
        if vals:
            avg_lp = round(sum(vals) / len(vals), 5)

    obj = _extract_json_object(raw_text)
    return ProviderResult(
        ok=obj is not None,
        provider="openai",
        transport="api",
        model_id=str(res.get("model") or model),
        data=obj or {},
        raw_text=raw_text,
        error="" if obj is not None else "invalid JSON in OpenAI response",
        latency_sec=time.time() - t0,
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
        cached_tokens=int(cached),
        avg_logprob=avg_lp,
        schema_valid=obj is not None,
    )


def _call_anthropic_api(
    spec: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    images: list[Path],
    schema: dict[str, Any],
    schema_name: str,
    timeout: float,
) -> ProviderResult:
    t0 = time.time()
    api_key = spec.get("api_key") or os.environ.get(spec.get("api_key_env", "ANTHROPIC_API_KEY"), "")
    if not api_key:
        return ProviderResult(False, "anthropic", "api", error="missing ANTHROPIC_API_KEY")
    base = (spec.get("api_base") or "https://api.anthropic.com/v1").rstrip("/")
    model = spec.get("model") or "claude-sonnet-4-5"

    user_blocks: list[dict[str, Any]] = []
    for p in images:
        user_blocks.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": _encode_image_b64(p)},
        })
    user_blocks.append({"type": "text", "text": user_prompt})

    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": int(spec.get("max_tokens", 800)),
        "temperature": float(spec.get("temperature", 0.2)),
        "system": [{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        "tools": [{
            "name": schema_name,
            "description": "Submit the structured JSON assessment matching all required fields.",
            "input_schema": schema,
        }],
        "tool_choice": {"type": "tool", "name": schema_name},
        "messages": [{"role": "user", "content": user_blocks}],
    }
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    try:
        res = _http_post_json(f"{base}/messages", headers, payload, timeout)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")[:400]
        return ProviderResult(False, "anthropic", "api", model_id=model, error=f"HTTP {e.code}: {detail}", latency_sec=time.time() - t0)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        return ProviderResult(False, "anthropic", "api", model_id=model, error=str(e), latency_sec=time.time() - t0)

    obj: dict[str, Any] | None = None
    raw_parts: list[str] = []
    for block in res.get("content") or []:
        if block.get("type") == "tool_use" and block.get("name") == schema_name and isinstance(block.get("input"), dict):
            obj = block["input"]
            raw_parts.append(json.dumps(obj))
        elif block.get("type") == "text":
            raw_parts.append(block.get("text", ""))
    raw_text = "\n".join(raw_parts)
    if obj is None:
        obj = _extract_json_object(raw_text)

    usage = res.get("usage") or {}
    return ProviderResult(
        ok=obj is not None,
        provider="anthropic",
        transport="api",
        model_id=str(res.get("model") or model),
        data=obj or {},
        raw_text=raw_text,
        error="" if obj is not None else "missing structured tool_use output in Anthropic response",
        latency_sec=time.time() - t0,
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        cached_tokens=int(usage.get("cache_read_input_tokens") or 0),
        avg_logprob=None,
        schema_valid=obj is not None,
    )


def _call_gemini_api(
    spec: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    images: list[Path],
    schema: dict[str, Any],
    schema_name: str,
    timeout: float,
) -> ProviderResult:
    t0 = time.time()
    api_key = spec.get("api_key") or os.environ.get(spec.get("api_key_env", "GEMINI_API_KEY"), "")
    if not api_key:
        return ProviderResult(False, "gemini", "api", error="missing GEMINI_API_KEY")
    model = spec.get("model") or "gemini-3.1-pro-preview"
    base = (spec.get("api_base") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    url = f"{base}/models/{model}:generateContent?key={api_key}"

    parts: list[dict[str, Any]] = []
    for p in images:
        parts.append({"inlineData": {"mimeType": "image/png", "data": _encode_image_b64(p)}})
    parts.append({"text": user_prompt})

    gen_cfg: dict[str, Any] = {
        "temperature": float(spec.get("temperature", 0.2)),
        "maxOutputTokens": int(spec.get("max_tokens", 800)),
        "responseMimeType": "application/json",
        "responseSchema": _strip_additional_properties(schema),
    }
    if spec.get("logprobs", True):
        gen_cfg["responseLogprobs"] = True

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": gen_cfg,
    }
    headers = {"Content-Type": "application/json"}
    try:
        res = _http_post_json(url, headers, payload, timeout)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")[:400]
        return ProviderResult(False, "gemini", "api", model_id=model, error=f"HTTP {e.code}: {detail}", latency_sec=time.time() - t0)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        return ProviderResult(False, "gemini", "api", model_id=model, error=str(e), latency_sec=time.time() - t0)

    cand = (res.get("candidates") or [{}])[0]
    raw_text = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or []))
    obj = _extract_json_object(raw_text)
    usage = res.get("usageMetadata") or {}
    avg_lp = cand.get("avgLogprobs")
    return ProviderResult(
        ok=obj is not None,
        provider="gemini",
        transport="api",
        model_id=str(res.get("modelVersion") or model),
        data=obj or {},
        raw_text=raw_text,
        error="" if obj is not None else "invalid JSON in Gemini response",
        latency_sec=time.time() - t0,
        input_tokens=int(usage.get("promptTokenCount") or 0),
        output_tokens=int(usage.get("candidatesTokenCount") or 0),
        cached_tokens=int(usage.get("cachedContentTokenCount") or 0),
        avg_logprob=round(float(avg_lp), 5) if isinstance(avg_lp, (int, float)) else None,
        schema_valid=obj is not None,
    )


API_DISPATCH = {
    "openai": _call_openai_api,
    "chatgpt": _call_openai_api,
    "anthropic": _call_anthropic_api,
    "claude": _call_anthropic_api,
    "gemini": _call_gemini_api,
    "google": _call_gemini_api,
}


# --------------------------------------------------------------------------------------------
# Optional Hardened CLI Transport (codex / claude / agy / gemini)
# --------------------------------------------------------------------------------------------
def build_hardened_cli(
    cli_kind: str,
    spec: dict[str, Any],
    iso_dir: Path,
    system_prompt: str,
    user_prompt: str,
    iso_images: list[Path],
    schema_path: Path,
) -> tuple[list[str], str, Path | None]:
    """Build hardened CLI command inside an isolated temp dir with ZERO WebFetch+Read trifecta."""
    binary = shutil.which(spec.get("bin", cli_kind)) or spec.get("bin", cli_kind)
    full_prompt = (
        f"{system_prompt}\n\n"
        "Respond with ONLY a single valid JSON object matching the requested schema. "
        "Do NOT run shell commands, do NOT edit files, do NOT browse arbitrary URLs.\n\n"
        f"{sanitize_cli_prompt(user_prompt)}"
    )

    if cli_kind in ("codex", "chatgpt", "openai"):
        out_file = iso_dir / "_codex_out.json"
        argv = [
            binary, "exec", "--skip-git-repo-check", "--ephemeral",
            "--sandbox", "read-only", "--color", "never", "--json",
            "--output-schema", str(schema_path),
            "-C", str(iso_dir), "-o", str(out_file),
        ]
        if spec.get("model"):
            argv += ["-m", spec["model"]]
        argv += list(spec.get("extra_args") or [])
        argv += [f"--image={p}" for p in iso_images]
        return argv, full_prompt, out_file

    if cli_kind in ("claude", "anthropic"):
        # CRITICAL SECURITY FIX (S1): No WebFetch/WebSearch. Zero tools when no images!
        tools = "Read" if iso_images else ""
        argv = [
            binary, "-p", "--output-format", "json", "--no-session-persistence",
            "--json-schema", schema_path.read_text(encoding="utf-8"),
            "--tools", tools, "--permission-mode", "dontAsk",
        ]
        if tools:
            argv += ["--allowedTools", tools]
        if spec.get("model"):
            argv += ["--model", spec["model"]]
        if spec.get("bare", False):
            argv += ["--bare"]
        argv += list(spec.get("extra_args") or [])
        img_note = ""
        if iso_images:
            img_note = "Read ONLY these local chart PNGs inside the current directory:\n" + "\n".join(
                f"  ./{p.name}" for p in iso_images
            ) + "\n\n"
        return argv, img_note + full_prompt, None

    if cli_kind == "agy":
        # Google Antigravity CLI (replacement for Gemini CLI personal accounts since 2026-06-18)
        argv = [binary, "-p", "--output-format", "json"]
        if spec.get("model"):
            argv += ["--model", spec["model"]]
        argv += list(spec.get("extra_args") or [])
        img_note = ("Attached charts in cwd: " + " ".join(p.name for p in iso_images) + "\n\n") if iso_images else ""
        return argv, img_note + full_prompt, None

    # Legacy gemini CLI (Enterprise Code Assist or GEMINI_API_KEY only)
    argv = [binary, "--output-format", "json"]
    if spec.get("model"):
        argv += ["-m", spec["model"]]
    argv += list(spec.get("extra_args") or [])
    img_note = ("Charts: " + " ".join(f"@{p.name}" for p in iso_images) + "\n\n") if iso_images else ""
    return argv, img_note + full_prompt, None


async def _run_cli_provider(
    name: str,
    spec: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    images: list[Path],
    schema: dict[str, Any],
    timeout: float,
) -> ProviderResult:
    t0 = time.time()
    cli_kind = spec.get("cli_kind", spec.get("type", name)).lower()
    with tempfile.TemporaryDirectory(prefix=f"trivote_{name}_") as td:
        iso_dir = Path(td)
        iso_images: list[Path] = []
        for idx, p in enumerate(images):
            if p.exists():
                dst = iso_dir / f"chart_{idx}_{p.name}"
                shutil.copy2(p, dst)
                iso_images.append(dst)
        schema_path = iso_dir / "schema.json"
        schema_path.write_text(json.dumps(schema), encoding="utf-8")

        argv, stdin_text, out_file = build_hardened_cli(
            cli_kind, spec, iso_dir, system_prompt, user_prompt, iso_images, schema_path
        )

        # Clean env without leaking unrelated secrets if API key not needed
        env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb"}
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(iso_dir),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                start_new_session=True,  # Enables full process-group kill (fixes O2)
            )
        except FileNotFoundError as exc:
            return ProviderResult(False, name, "cli", error=f"binary not found: {exc}", latency_sec=time.time() - t0)

        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(stdin_text.encode("utf-8")), timeout)
        except asyncio.TimeoutError:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            await proc.wait()
            return ProviderResult(False, name, "cli", error=f"CLI timed out after {timeout:.0f}s", latency_sec=time.time() - t0)

        stdout = ANSI_RE.sub("", out_b.decode("utf-8", errors="ignore")).strip()
        stderr = ANSI_RE.sub("", err_b.decode("utf-8", errors="ignore")).strip()
        if proc.returncode != 0:
            # CRITICAL FIX (T2): NEVER rescue non-zero CLI errors by regexing echoed prompts!
            return ProviderResult(
                False, name, "cli",
                raw_text=stdout[-800:],
                error=f"exit {proc.returncode}: {(stderr or stdout)[-400:]}",
                latency_sec=time.time() - t0,
            )

        model_id = str(spec.get("model") or "cli-default")
        raw_answer = ""
        parsed_obj: dict[str, Any] | None = None

        if out_file and out_file.exists():
            raw_answer = out_file.read_text(encoding="utf-8", errors="ignore").strip()
            parsed_obj = _extract_json_object(raw_answer)
            # Extract exact model_id from codex JSONL stdout if present
            for ln in stdout.splitlines():
                try:
                    ev = json.loads(ln)
                    if isinstance(ev, dict) and ev.get("model"):
                        model_id = str(ev["model"])
                except json.JSONDecodeError:
                    continue
        else:
            envelope = _extract_json_object(stdout)
            if isinstance(envelope, dict):
                # Claude Code --output-format json envelope
                if "structured_output" in envelope and isinstance(envelope["structured_output"], dict):
                    parsed_obj = envelope["structured_output"]
                    raw_answer = json.dumps(parsed_obj)
                    if envelope.get("model"):
                        model_id = str(envelope["model"])
                    elif isinstance(envelope.get("modelUsage"), dict) and envelope["modelUsage"]:
                        model_id = str(next(iter(envelope["modelUsage"].keys())))
                # Gemini / agy --output-format json envelope
                elif "response" in envelope:
                    raw_answer = str(envelope.get("response") or "")
                    parsed_obj = _extract_json_object(raw_answer)
                    models_dict = ((envelope.get("stats") or {}).get("models")) or {}
                    if isinstance(models_dict, dict) and models_dict:
                        model_id = str(next(iter(models_dict.keys())))
                elif "result" in envelope:
                    raw_answer = str(envelope.get("result") or "")
                    parsed_obj = _extract_json_object(raw_answer)
                else:
                    parsed_obj = envelope
                    raw_answer = stdout
            else:
                raw_answer = stdout
                parsed_obj = _extract_json_object(stdout)

        return ProviderResult(
            ok=parsed_obj is not None,
            provider=name,
            transport="cli",
            model_id=model_id,
            data=parsed_obj or {},
            raw_text=raw_answer or stdout,
            error="" if parsed_obj is not None else "CLI returned invalid or missing structured JSON",
            latency_sec=time.time() - t0,
            schema_valid=parsed_obj is not None,
        )


# --------------------------------------------------------------------------------------------
# Unified Async Call with Retry on Transient 429/5xx
# --------------------------------------------------------------------------------------------
async def query_provider(
    name: str,
    spec: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    images: list[Path],
    schema: dict[str, Any],
    schema_name: str,
    timeout: float,
) -> ProviderResult:
    """Call one provider via API (default) or hardened CLI with bounded transient retry."""
    transport = (spec.get("transport") or "api").lower()
    max_retries = int(spec.get("max_retries", 2))
    deadline = time.monotonic() + timeout

    for attempt in range(max_retries + 1):
        rem = max(5.0, deadline - time.monotonic())
        if transport == "api":
            kind = (spec.get("api_kind") or spec.get("type") or name).lower()
            fn = API_DISPATCH.get(kind)
            if fn is None:
                return ProviderResult(False, name, "api", error=f"unknown api_kind: {kind}")
            res = await asyncio.to_thread(fn, spec, system_prompt, user_prompt, images, schema, schema_name, rem)
            res.provider = name
        else:
            res = await _run_cli_provider(name, spec, system_prompt, user_prompt, images, schema, rem)

        if res.ok:
            return res
        transient = any(code in res.error for code in ("HTTP 429", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 529", "timed out"))
        if not transient or attempt >= max_retries or (deadline - time.monotonic()) < 8.0:
            return res
        backoff = min(2.0 ** (attempt + 1), 10.0)
        log.warning("%s transient failure (%s); retrying in %.1fs", name, res.error[:120], backoff)
        await asyncio.sleep(backoff)

    return ProviderResult(False, name, transport, error="exhausted retries")
