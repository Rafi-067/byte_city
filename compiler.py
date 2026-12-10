import asyncio
import json
import random
import re
import sys
import time
import traceback

import httpx

from config import API_KEY, COMPILE_DEADLINE_S, FALLBACK_MODELS, LLM_TIMEOUT_S, MODEL, SEVERITY, SPEC_TEXT
from features import BUILTINS, FEATS

CACHE = {}  # rule text -> compiled rule (pure, safe to share between sessions)

INSTRUCTIONS = """You compile ONE Night Watch fraud rule, written in English, into JSON.
Output ONLY one JSON object, no prose, no code fences:
{"when": condition, "then": {"decision": "APPROVE|HOLD|DECLINE", "reason": "<reason code>", "freeze": bool}, "stop": bool}
condition = {"fact": keyword, "op": operator, "value": value} | {"all": [...]} | {"any": [...]} | {"not": condition}

Hard rules:
- Use only keywords from the keyword table below. Pick the single keyword whose definition matches exactly: same account vs customer vs card vs device vs payee, which event kinds, which window, whether the current event counts.
- If the text uses something the table does not define (a score, or a window the table does not list), use the fact name "unknown.<short name>". Never substitute a nearby keyword. Enforce the text literally, even if it looks like a mistake.
- "X or more" / "at least X" = gte. "more than X" = gt. "X or less" / "no more than X" = lte. "less than X" = lt.
- Types are strict: "the number 1" is the integer 1, "the string \\"7000\\"" is "7000", booleans are true/false.
- Copy every number and every quoted string exactly. Enum words map to the table values ("elderly customers" = "ELDERLY", "aged 60 or more" = "60+", "sent by RTGS" = "RTGS").
- freeze is true only if the text says to freeze the account. stop is true only if it says not to check any further rules.
- reason is one of ACCOUNT_TAKEOVER, MULE_ACTIVITY, SOCIAL_ENGINEERING_SCAM, CARD_TESTING, DORMANT_REACTIVATION, NONE.

REFERENCE DOCUMENT:
"""
SYSTEM = {"parts": [{"text": INSTRUCTIONS + SPEC_TEXT}]}
_client = None
OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}


def known(n):
    return n.startswith("event.") or n in BUILTINS or n in FEATS


def clean(c):
    """Validate structure, rename unknown facts to unknown.*. Return False if malformed."""
    if not isinstance(c, dict):
        return False
    for k in ("all", "any"):
        if k in c:
            return isinstance(c[k], list) and all(clean(x) for x in c[k])
    if "not" in c:
        return clean(c["not"])
    if not isinstance(c.get("fact"), str) or c.get("op") not in OPS:
        return False
    if not known(c["fact"]):
        c["fact"] = "unknown." + c["fact"]
    return True


def sanity(text, c):
    dumped = json.dumps(c, ensure_ascii=False)
    for n in re.findall(r"-?\d+", text):
        if n not in dumped:
            return False
    for q in re.findall(r'"([^"]+)"', text):
        if q not in dumped:
            return False
    return True


RETRY_STATUSES = {429, 503}
BACKOFFS = (0.5, 1.5, 3.0)


async def call_llm(text, timeout, model=MODEL):
    global _client
    if _client is None:
        _client = httpx.AsyncClient()
    r = await _client.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": API_KEY, "content-type": "application/json"},
        json={
            "systemInstruction": SYSTEM,
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 1200,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 0},
            },
        },
        timeout=timeout,
    )
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    out = "".join(p.get("text", "") for p in parts)
    return json.loads(out[out.index("{"): out.rindex("}") + 1])


def _retry_delay(attempt, deadline, exc=None):
    base = BACKOFFS[min(attempt, len(BACKOFFS) - 1)]
    if isinstance(exc, httpx.HTTPStatusError):
        ra = exc.response.headers.get("retry-after")
        if ra and ra.isdigit():
            base = max(base, float(ra))
    delay = base + random.uniform(0.05, 0.35)
    left = deadline - time.monotonic()
    return min(delay, max(0.0, left - 1.0))


async def compile_text(text):
    if text in CACHE:
        return CACHE[text]
    deadline = time.monotonic() + COMPILE_DEADLINE_S
    models = list(dict.fromkeys([MODEL, *FALLBACK_MODELS]))
    best = None
    errors = []
    for model in models:
        for attempt in range(len(BACKOFFS)):
            left = deadline - time.monotonic()
            if left < 1.0:
                errors.append(f"{model}: deadline exceeded")
                break
            try:
                c = await call_llm(text, min(left, LLM_TIMEOUT_S), model=model)
                print(f"[compiler] call_llm succeeded model={model} attempt={attempt + 1}", file=sys.stderr)
                t = c.get("then") or {}
                if not (clean(c.get("when")) and t.get("decision") in SEVERITY and isinstance(c.get("stop"), bool)):
                    errors.append(f"{model}#attempt{attempt + 1}: invalid rule shape")
                    continue
                c = {"when": c["when"], "stop": c["stop"],
                     "then": {"decision": t["decision"], "reason": t.get("reason", "NONE"), "freeze": bool(t.get("freeze"))}}
                best = c
                if sanity(text, c):
                    CACHE[text] = c
                    return c
                errors.append(f"{model}#attempt{attempt + 1}: sanity check failed")
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                errors.append(f"{model}#attempt{attempt + 1}: HTTP {status}")
                if status == 404:
                    print(f"[compiler] warning: attempt={attempt + 1} model={model} status=404; skipping model", file=sys.stderr)
                    break  # model unavailable; try next fallback model immediately
                if status in RETRY_STATUSES:
                    delay = _retry_delay(attempt, deadline, exc)
                    print(f"[compiler] warning: attempt={attempt + 1} model={model} status={status}; retrying in {delay:.2f}s", file=sys.stderr)
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                if best is not None:
                    return best
                traceback.print_exc()
                raise RuntimeError(f"Rule compilation failed: {'; '.join(errors)}") from exc
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                errors.append(f"{model}#attempt{attempt + 1}: {type(exc).__name__}")
                delay = _retry_delay(attempt, deadline, exc)
                print(f"[compiler] warning: attempt={attempt + 1} model={model} error={type(exc).__name__}; retrying in {delay:.2f}s", file=sys.stderr)
                if delay > 0:
                    await asyncio.sleep(delay)
            except Exception as exc:
                errors.append(f"{model}#attempt{attempt + 1}: {type(exc).__name__}: {exc}")
                print(f"[compiler] warning: attempt={attempt + 1} model={model} error={type(exc).__name__}", file=sys.stderr)
        if deadline - time.monotonic() < 1.0:
            break
    if best is not None:
        return best
    err_msg = f"Rule compilation failed across {models}: {'; '.join(errors)}"
    print(f"[compiler] error: {err_msg}", file=sys.stderr)
    raise RuntimeError(err_msg)


async def compile_ruleset(rs):
    rules = [r for r in rs["rules"] if r.get("enabled") is True and isinstance(r.get("text"), str)]
    done = await asyncio.gather(*[compile_text(r["text"]) for r in rules], return_exceptions=True)
    out = []
    for r, c in zip(rules, done):
        if isinstance(c, dict):  # a rule that failed to compile is skipped, never a 422
            out.append({"id": r["id"], "priority": r["priority"], **c})
    return {"default": rs["default"], "rules": out}
