# Night Watch — Fraud Decision Engine

FastAPI service that validates incoming financial/security events, compiles English fraud rules via Gemini, computes rolling-window & counterparty features, and evaluates rules in sequence order.

## Project Structure

- `main.py` — FastAPI entrypoint (`GET /`, `GET /health`, `POST /decide`) and re-exports (`CACHE`, `compile_text`, `SESSIONS`).
- `config.py` — Environment configuration (`API_KEY`, `MODEL`, `FALLBACK_MODELS`, `COMPILE_DEADLINE_S`, `LLM_TIMEOUT_S`), `DHAKA` timezone, `SPEC_TEXT` (`rules_spec.md`), and event/severity constants (`OUT`, `IN`, `SEVERITY`).
- `validation.py` — Timestamp/type checks (`parse_ts`, `isint`, `ok_kind`), event schemas (`TYPES`, `ENVELOPE`), and `validate()`.
- `features.py` — Rolling-window and builtin feature definitions (`FEATS`, `BUILTINS`, `compute_feature()`, `get_fact()`).
- `evaluator.py` — Condition evaluator (`leaf()`, `eval_cond()`, `combine()`, `run_rules()`).
- `compiler.py` — Gemini rule compiler with in-memory `CACHE`, retry backoff + jitter (`503`/`429`/timeouts), fallback model chain, and `compile_text()` / `compile_ruleset()`.
- `session.py` — `Session` state, sequence ordering & gap-timeout pump (`pump()`, `arm()`, `giveup()`), verdict/balance/hold handling, and `engine()`.
- `replay.py`, `burst_test.py`, `edge_test.py` — Replay and test scripts (with `Night_Watch_Night_0.json` and `rules_spec.md`).

## Setup

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="AIza..."   # or GOOGLE_API_KEY
```

### Environment Variables

| Variable | Default | Description |
|---|---|---|
| `GEMINI_API_KEY` | *(fallback in `config.py`)* | Gemini API key (also checks `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`) |
| `MODEL` | `gemini-3.8-flash` | Primary Gemini model ID |
| `FALLBACK_MODELS` | `gemini-3.6-flash,gemini-3.5-flash-lite` | Comma-separated fallback models on persistent `503`/`429`/`404` |
| `COMPILE_DEADLINE_S` | `25.0` | Total time budget (seconds) per `compile_text()` call |
| `LLM_TIMEOUT_S` | `8.0` | Per-request timeout (seconds) for `call_llm()` |

## Running the Server

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

Endpoints:
- `GET /` — Returns `{"status": "ok"}`
- `GET /health` — Returns `{"status": "ok"}`
- `POST /decide` — Validates and processes an event payload

## Testing

### 1. Rule Compiler Test

```bash
python -c "import asyncio,main,json;print(json.dumps(asyncio.run(main.compile_text('If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.')),indent=1))"
```

Compiler behavior:
- Retries `503`, `429`, and transient timeout/transport errors with exponential backoff (`0.5s`, `1.5s`, `3.0s`) + jitter, logging a one-line warning to `stderr`.
- Skips immediately to the next fallback model on `404`.
- Logs `[compiler] call_llm succeeded model=<model> attempt=<n>` to `stderr` on success.
- Raises a `RuntimeError` with per-model/per-attempt failure details if all models/retries fail (while `compile_ruleset()` catches exceptions via `asyncio.gather(..., return_exceptions=True)` and skips failed rules).

### 2. Replay & Integration Tests

```bash
# In-process replay (uses hand-compiled Night 0 rules in compiler.CACHE)
python replay.py

# Replay against a running server
python replay.py Night_Watch_Night_0.json https://byte-city.onrender.com

# Burst and edge-case tests
python burst_test.py
python edge_test.py
```
