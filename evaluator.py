import unicodedata

from config import SEVERITY
from features import BUILTINS, FEATS, get_fact
from validation import isint


def tag(x):
    if isinstance(x, bool):
        return "b"
    if isint(x):
        return "n"
    if isinstance(x, str):
        return "s"
    return type(x).__name__


def norm(x):
    return unicodedata.normalize("NFC", x).lower()


def leaf(fv, op, val):
    if op == "is_missing":
        return fv is None
    if fv is None:
        return False
    if op in ("eq", "neq"):
        if tag(fv) != tag(val):
            return False
        return fv == val if op == "eq" else fv != val
    if op in ("gt", "gte", "lt", "lte"):
        if not (isint(fv) and isint(val)):
            return False
        return {"gt": fv > val, "gte": fv >= val, "lt": fv < val, "lte": fv <= val}[op]
    if op in ("in", "not_in"):
        if not isinstance(val, list):
            return False
        found = any(tag(x) == tag(fv) and x == fv for x in val)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(fv, str) or not isinstance(val, list):
            return False
        f = norm(fv)
        return any(isinstance(x, str) and norm(x) in f for x in val)
    return False


def eval_cond(c, getf):
    if "all" in c:
        return all(eval_cond(x, getf) for x in c["all"])
    if "any" in c:
        return any(eval_cond(x, getf) for x in c["any"])
    if "not" in c:
        return not eval_cond(c["not"], getf)
    return leaf(getf(c["fact"]), c["op"], c.get("value"))


def fact_names(c, out):
    if "all" in c or "any" in c:
        for x in c.get("all", []) + c.get("any", []):
            fact_names(x, out)
    elif "not" in c:
        fact_names(c["not"], out)
    else:
        out.append(c["fact"])


def combine(matched, default):
    """Decision and reasons when several rules match. UNVERIFIED: most severe decision wins,
    reasons come from the matched rules with that decision, in evaluation order."""
    if not matched:
        return default["decision"], [default["reason"]]
    top = max(SEVERITY[r["then"]["decision"]] for r in matched)
    dec = [d for d, v in SEVERITY.items() if v == top][0]
    reasons = []
    for r in matched:
        if r["then"]["decision"] == dec and r["then"]["reason"] not in reasons:
            reasons.append(r["then"]["reason"])
    return dec, reasons


def run_rules(rs, ev, s, bal_before):
    cache = {}

    def getf(n):
        if n not in cache:
            cache[n] = get_fact(n, ev, s, bal_before)
        return cache[n]

    rules = sorted(rs["rules"], key=lambda r: (r["priority"], r["id"]))
    matched = []
    for r in rules:
        if eval_cond(r["when"], getf):
            matched.append(r)
            if r["stop"]:
                break
    names = []
    for r in rs["rules"]:
        fact_names(r["when"], names)
    facts = {}
    for n in names:
        if not n.startswith("event.") and (n in FEATS or n in BUILTINS):
            facts[n] = getf(n)
    dec, reasons = combine(matched, rs["default"])
    return dec, reasons, matched, facts
