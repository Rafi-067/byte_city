import asyncio
import json
import traceback

from compiler import compile_ruleset
from config import IN, OUT
from evaluator import run_rules
from validation import parse_ts

SESSIONS = {}


class Session:
    def __init__(self, cfg):
        self.next_seq = 1
        self.pending, self.futures, self.payloads, self.results = {}, {}, {}, {}
        self.lock = asyncio.Lock()
        self.timer, self.timer_for = None, None
        self.gap = cfg["gap_timeout_ms"] / 1000
        self.cap = cfg["hold_capacity_per_hour"]
        self.cap_used = {}
        self.bal = {a["account_id"]: a["balance"] for a in cfg["accounts"]}
        self.frozen, self.fraud = set(), set()
        self.holds, self.by_seq, self.history = {}, {}, []
        self.ruleset = {"default": cfg["rules"].get("default", {"decision": "APPROVE", "reason": "NONE"}), "rules": []}


def ack():
    return 200, {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def err(status, code):
    return status, {"error": code}


def money_resp(dec, reasons, matched, actions, bal, facts, expl):
    return 200, {"decision": dec, "reason_codes": reasons, "matched_rules": matched, "actions": actions,
                 "balance_after": bal, "facts": facts, "explanation": expl}


def verdict(s, ev):
    ref = s.by_seq.get(ev["ref_seq"])
    if ref is None:
        return
    if ev["verdict"] == "FRAUD" and ref["type"] == "TRANSFER":
        s.fraud.add(ref["counterparty"]["account_id"])
    h = s.holds.get(ev["ref_seq"])
    if h and h["open"]:
        h["open"] = False
        if ev["verdict"] == "FRAUD":
            s.bal[h["acct"]] += h["amt"]
        elif h["cp"]:
            s.bal[h["cp"]] += h["amt"]


def money_out(s, ev):
    acct, amt = ev["account_id"], ev["amount"]
    before = s.bal[acct]
    if acct in s.frozen:
        return money_resp("DECLINE", ["ACCOUNT_FROZEN"], [], [], before, {}, "Declined: the account is frozen.")
    if before < amt:
        return money_resp("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], before, {}, "Declined: balance is lower than the amount.")
    dec, reasons, matched, facts = run_rules(s.ruleset, ev, s, before)
    if dec == "HOLD":
        key = (ev["_dt"].date(), ev["_dt"].hour)
        if s.cap_used.get(key, 0) >= s.cap:
            dec, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
        else:
            s.cap_used[key] = s.cap_used.get(key, 0) + 1
    actions = []
    if dec == "DECLINE" and any(r["then"]["decision"] == "DECLINE" and r["then"]["freeze"] for r in matched):
        actions = [{"type": "FREEZE", "account_id": acct}]
        s.frozen.add(acct)
    internal_cp = None
    if ev["type"] == "TRANSFER" and ev["rail"] == "INTERNAL":
        internal_cp = ev["counterparty"]["account_id"]
    if dec == "APPROVE":
        s.bal[acct] -= amt
        if internal_cp:
            s.bal[internal_cp] += amt
    elif dec == "HOLD":
        s.bal[acct] -= amt
        s.holds[ev["seq"]] = {"acct": acct, "amt": amt, "cp": internal_cp, "open": True}
    ids = [r["id"] for r in matched]
    expl = f"{dec} by {', '.join(ids) or 'default'} ({', '.join(reasons)}); facts: " + \
           ", ".join(f"{k}={json.dumps(v)}" for k, v in facts.items()) + "."
    return money_resp(dec, reasons, ids, actions, s.bal[acct], facts, expl)


async def process(s, ev, task):
    t = ev["type"]
    if t in ("SESSION_START", "RULES_UPDATE"):
        try:
            s.ruleset = await task
        except Exception:
            traceback.print_exc()
        res = ack()
    elif t == "ANALYST_VERDICT":
        verdict(s, ev)
        res = ack()
    elif t in IN:
        s.bal[ev["account_id"]] += ev["amount"]
        res = money_resp("APPROVE", ["NONE"], [], [], s.bal[ev["account_id"]], {}, "Money coming in is credited.")
    elif t in OUT:
        res = money_out(s, ev)
    else:
        res = ack()
    s.history.append(ev)
    s.by_seq[ev["seq"]] = ev
    return res


async def pump(s):
    async with s.lock:
        while s.next_seq in s.pending:
            seq = s.next_seq
            ev, task = s.pending.pop(seq)
            try:
                res = await process(s, ev, task)
            except Exception:
                traceback.print_exc()
                res = ack()
            s.results[seq] = res
            s.futures[seq].set_result(res)
            s.next_seq += 1
        arm(s)


def arm(s):
    if not s.pending:
        if s.timer:
            s.timer.cancel()
        s.timer = None
        return
    if s.timer is None or s.timer_for != s.next_seq:
        if s.timer:
            s.timer.cancel()
        s.timer_for = s.next_seq
        s.timer = asyncio.get_running_loop().call_later(
            s.gap, lambda: asyncio.create_task(giveup(s, s.timer_for)))


async def giveup(s, expected):
    s.timer = None
    if s.lock.locked() or s.next_seq != expected or not s.pending or s.next_seq in s.pending:
        return
    s.next_seq = min(s.pending)  # the missing slots are given up
    await pump(s)


def payload_key(b):
    return json.dumps({k: v for k, v in b.items() if k != "received_at"}, sort_keys=True)


async def engine(b):
    sid, t, seq = b["session_id"], b["type"], b["seq"]
    s = SESSIONS.get(sid)
    if s is None:
        if t != "SESSION_START":
            return err(400, "UNKNOWN_SESSION")
        s = SESSIONS[sid] = Session(b["config"])
    key = payload_key(b)
    if seq in s.payloads:
        if s.payloads[seq] != key:
            return err(409, "PAYLOAD_MISMATCH")
        return await s.futures[seq]
    if t in IN or t in OUT:
        if b["account_id"] not in s.bal:
            return err(400, "UNKNOWN_ACCOUNT")
        if t == "TRANSFER" and b["rail"] == "INTERNAL" and b["counterparty"]["account_id"] not in s.bal:
            return err(400, "UNKNOWN_ACCOUNT")
    if seq < s.next_seq:
        return err(409, "STALE_SEQ")
    dt = parse_ts(b["ts"])
    b["_dt"], b["_t"] = dt, int(dt.timestamp())
    task = None
    if t == "SESSION_START":
        task = asyncio.create_task(compile_ruleset(b["config"]["rules"]))
    elif t == "RULES_UPDATE":
        task = asyncio.create_task(compile_ruleset(b["rules"]))
    fut = asyncio.get_running_loop().create_future()
    s.payloads[seq], s.futures[seq], s.pending[seq] = key, fut, (b, task)
    asyncio.create_task(pump(s))
    return await fut
