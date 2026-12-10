import re
from datetime import date, datetime

from config import DHAKA

TS_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-]\d\d:\d\d)$")
DATE_RE = re.compile(r"^\d{4}-\d\d-\d\d$")


def parse_ts(s):
    if not isinstance(s, str) or not TS_RE.match(s):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(DHAKA)
    except ValueError:
        return None


def isint(x):
    return isinstance(x, int) and not isinstance(x, bool)


def ok_kind(v, kind):
    if kind == "str":
        return isinstance(v, str)
    if kind == "int":
        return isint(v)
    if kind == "nn":
        return isint(v) and v >= 0
    if kind == "pos":
        return isint(v) and v > 0
    if kind == "seq":
        return isint(v) and v >= 1
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "ts":
        return parse_ts(v) is not None
    if kind == "date":
        if not isinstance(v, str) or not DATE_RE.match(v):
            return False
        try:
            date.fromisoformat(v)
            return True
        except ValueError:
            return False
    if kind == "list":
        return isinstance(v, list)
    if kind == "obj":
        return isinstance(v, dict)
    if isinstance(kind, tuple):
        return isinstance(v, str) and v in kind
    return False


SEG = ("STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL")
AGE = ("18-25", "26-35", "36-45", "46-59", "60+")
RAIL = ("NPSB", "BEFTN", "RTGS", "INTERNAL")
CUST = {"id": "str", "segment": SEG, "age_band": AGE, "account_age_days": "nn",
        "last_active_days": "nn", "avg_monthly_out": "nn", "home_geo": "str"}
CP = {"account_id": "str", "bank": "str", "name": "str", "first_seen": "date?"}
BEN = {"account_id": "str", "bank": "str", "name": "str"}
MERCH = {"id": "str", "category": "str", "country": "str"}
RULES = {"version": "str", "default": "obj", "rules": "list"}
CONFIG = {"night_start": "ts", "night_end": "ts", "hold_capacity_per_hour": "nn",
          "gap_timeout_ms": "nn", "accounts": "list", "rules": RULES}
MONEY = {"customer": CUST, "account_id": "str", "amount": "pos"}

TYPES = {
    "ANALYST_VERDICT": {"ref_seq": "int", "verdict": ("FRAUD", "LEGIT")},
    "BENEFICIARY_ADD": {"customer": CUST, "beneficiary": BEN},
    "BILL_PAY": {**MONEY, "biller_category": "str"},
    "CARD_TXN": {**MONEY, "card_id": "str", "merchant": MERCH, "entry_mode": ("ONLINE", "POS")},
    "DEVICE_CHANGE": {"customer": CUST, "old_device_id": "str", "new_device_id": "str"},
    "LOGIN": {"customer": CUST, "device_id": "str", "geo": "str", "success": "bool"},
    "MFS_CASHOUT": {**MONEY, "agent_id": "str", "geo": "str"},
    "PASSWORD_RESET": {"customer": CUST, "device_id": "str", "method": "str"},
    "REMITTANCE_IN": {**MONEY, "source_country": "str"},
    "RULES_UPDATE": {"rules": RULES},
    "SALARY_CREDIT": {**MONEY, "source": "str"},
    "SESSION_END": {},
    "SESSION_START": {"config": CONFIG},
    "SIM_SWAP": {"customer": CUST},
    "TRANSFER": {**MONEY, "rail": RAIL, "device_id": "str", "geo": "str", "counterparty": CP},
}
ENVELOPE = {"session_id": "str", "seq": "seq", "ts": "ts", "received_at": "ts"}


def check_obj(obj, spec):
    for field, kind in spec.items():
        nullable = kind == "date?"
        if field not in obj or (obj[field] is None and not nullable):
            return "MISSING_FIELD"
        v = obj[field]
        if nullable:
            if v is not None and not ok_kind(v, "date"):
                return "INVALID_FIELD"
        elif isinstance(kind, dict):
            if not isinstance(v, dict):
                return "INVALID_FIELD"
            e = check_obj(v, kind)
            if e:
                return e
        elif not ok_kind(v, kind):
            return "INVALID_FIELD"
    return None


def validate(b):
    if "type" not in b or b["type"] is None:
        return "MISSING_FIELD"
    if not isinstance(b["type"], str):
        return "INVALID_FIELD"
    if b["type"] not in TYPES:
        return "UNKNOWN_TYPE"
    e = check_obj(b, ENVELOPE) or check_obj(b, TYPES[b["type"]])
    if e:
        return e
    if "memo" in b and b["memo"] is not None and not isinstance(b["memo"], str):
        return "INVALID_FIELD"
    t = b["type"]
    if t == "SESSION_START":
        for a in b["config"]["accounts"]:
            if not isinstance(a, dict):
                return "INVALID_FIELD"
            e = check_obj(a, {"account_id": "str", "customer_id": "str", "balance": "int"})
            if e:
                return e
    return None
