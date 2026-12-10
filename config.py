import os
from datetime import timedelta, timezone

DHAKA = timezone(timedelta(hours=6))
HERE = os.path.dirname(os.path.abspath(__file__))

API_KEY = (
    os.environ.get("GEMINI_API_KEY")
    or os.environ.get("GOOGLE_API_KEY")
    or os.environ.get("ANTHROPIC_API_KEY")
)
MODEL = os.environ.get("MODEL", "gemini-3.8-flash")
FALLBACK_MODELS = [m.strip() for m in os.environ.get("FALLBACK_MODELS", "gemini-3.6-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
COMPILE_DEADLINE_S = float(os.environ.get("COMPILE_DEADLINE_S", "25.0"))
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "8.0"))
SPEC_TEXT = open(os.path.join(HERE, "rules_spec.md"), encoding="utf-8").read()

OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}
