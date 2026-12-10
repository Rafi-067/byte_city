from datetime import date

from validation import isint

KEY = {
    "account": lambda e: e.get("account_id"),
    "customer": lambda e: (e.get("customer") or {}).get("id"),
    "card": lambda e: e.get("card_id"),
    "device": lambda e: e.get("device_id"),
    "payee": lambda e: (e.get("counterparty") or {}).get("account_id"),
}
FIELD = {
    "amount": lambda e: e.get("amount"),
    "agent": lambda e: e.get("agent_id"),
    "customer": lambda e: (e.get("customer") or {}).get("id"),
    "device": lambda e: e.get("device_id"),
    "account": lambda e: e.get("account_id"),
    "memo": lambda e: e.get("memo"),
    "method": lambda e: e.get("method"),
    "new_device": lambda e: e.get("new_device_id"),
}
FAIL = lambda e: e.get("success") is False
OK = lambda e: e.get("success") is True
NEW_PAYEE = lambda e: (e.get("counterparty") or {}).get("first_seen") is None
FEATS = {}


def feat(name, types, key, w, agg, field=None, flt=None, cur=False):
    FEATS[name] = dict(types=set(types.split(",")), key=key, w=w, agg=agg, field=field, flt=flt, cur=cur)


OUTS = "TRANSFER,MFS_CASHOUT,CARD_TXN,BILL_PAY"
feat("f.agents_90m", "MFS_CASHOUT", "account", 90, "distinct", "agent", cur=True)
feat("f.bills_20m", "BILL_PAY", "account", 20, "count")
feat("f.card_30m", "CARD_TXN", "card", 30, "count")
feat("f.card_cnt_5m", "CARD_TXN", "card", 5, "count")
feat("f.card_count_10m", "CARD_TXN", "card", 10, "count")
feat("f.card_max_120m", "CARD_TXN", "card", 120, "max", "amount", cur=True)
feat("f.card_max_30m", "CARD_TXN", "card", 30, "max", "amount")
feat("f.card_txn_15m", "CARD_TXN", "card", 15, "count")
feat("f.cash_count_60m", "MFS_CASHOUT", "customer", 60, "count")
feat("f.cash_max_45m", "MFS_CASHOUT", "account", 45, "max", "amount")
feat("f.cashouts_10m", "MFS_CASHOUT", "account", 10, "count")
feat("f.cp_senders_30m", "TRANSFER", "payee", 30, "distinct", "account", cur=True)
feat("f.cust_amt_60m", "TRANSFER,LOGIN", "customer", 60, "sum", "amount")
feat("f.dev_big_60m", "TRANSFER,MFS_CASHOUT", "device", 60, "count", flt=lambda e: isint(e.get("amount")) and e["amount"] >= 10000)
feat("f.dev_fail_30m", "LOGIN", "device", 30, "count", flt=FAIL)
feat("f.dev_people_60m", "LOGIN,TRANSFER", "device", 60, "distinct", "customer")
feat("f.devices_60m", "LOGIN", "customer", 60, "distinct", "device")
feat("f.failed_25m", "LOGIN", "customer", 25, "count", flt=FAIL)
for n in (20, 30, 45, 60):
    feat(f"f.failed_logins_{n}m", "LOGIN", "customer", n, "count", flt=FAIL)
feat("f.last_memo", "TRANSFER", "account", None, "last", "memo")
feat("f.last_out_memo", "TRANSFER,MFS_CASHOUT", "account", None, "last", "memo")
feat("f.last_reset_method", "PASSWORD_RESET", "customer", None, "last", "method")
feat("f.mins_since_device_change", "DEVICE_CHANGE", "customer", None, "since")
feat("f.mins_since_fail", "LOGIN", "customer", None, "since", flt=FAIL)
feat("f.mins_since_login", "LOGIN", "customer", None, "since", flt=OK)
feat("f.mins_since_out", OUTS, "account", None, "since")
feat("f.mins_since_reset", "PASSWORD_RESET", "customer", None, "since")
feat("f.mins_since_sim_swap", "SIM_SWAP", "customer", None, "since")
feat("f.new_device", "DEVICE_CHANGE", "customer", None, "last", "new_device")
feat("f.out_cnt_60m", OUTS, "account", 60, "count")
for n in (10, 15, 20, 25, 30):
    feat(f"f.out_count_{n}m", OUTS, "account", n, "count")
feat("f.out_new_sum_90m", "TRANSFER", "account", 90, "sum", "amount", flt=NEW_PAYEE)
feat("f.out_sum_30m_inc", OUTS, "account", 30, "sum", "amount", cur=True)
for n in (15, 30, 60, 90):
    feat(f"f.out_sum_{n}m", OUTS, "account", n, "sum", "amount")
feat("f.payers_60m", "TRANSFER", "payee", 60, "distinct", "account")
feat("f.senders_15m", "TRANSFER", "payee", 15, "distinct", "account", cur=True)
feat("f.senders_to_cp_60m", "TRANSFER", "payee", 60, "distinct", "account", cur=True)
feat("f.small_card_10m", "CARD_TXN", "card", 10, "count", flt=lambda e: isint(e.get("amount")) and e["amount"] <= 100)
feat("f.tr_max_60m", "TRANSFER", "account", 60, "max", "amount")

BUILTINS = {"account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
            "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
            "counterparty.mins_since_beneficiary_add"}


def compute_feature(name, ev, hist):
    sp = FEATS[name]
    k = KEY[sp["key"]](ev)
    if k is None:
        return None
    t = ev["_t"]
    pool = hist + [ev] if sp["cur"] else hist
    sel = []
    for e in pool:
        if e["type"] not in sp["types"] or KEY[sp["key"]](e) != k:
            continue
        if sp["flt"] and not sp["flt"](e):
            continue
        if sp["w"] is not None and not (t - sp["w"] * 60 <= e["_t"] <= t):
            continue
        sel.append(e)
    agg = sp["agg"]
    if agg == "count":
        return len(sel)
    vals = [FIELD[sp["field"]](e) for e in sel] if sp["field"] else []
    if agg == "sum":
        return sum(v for v in vals if isint(v))
    if agg == "max":
        nums = [v for v in vals if isint(v)]
        return max(nums) if nums else None
    if agg == "distinct":
        return len({(type(v).__name__, v) for v in vals if v is not None})
    if not sel:
        return None
    if agg == "last":
        return FIELD[sp["field"]](sel[-1])
    return (t - sel[-1]["_t"]) // 60  # since


def get_fact(name, ev, s, bal_before):
    if name.startswith("event."):
        cur = ev
        for part in name[6:].split("."):
            if part.startswith("_") or not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur
    if name in FEATS:
        return compute_feature(name, ev, s.history)
    t = ev["type"]
    cp = ev.get("counterparty") or {}
    if name == "account.balance":
        return bal_before
    if name == "txn.hour":
        return ev["_dt"].hour
    if name == "txn.geo_is_home":
        return None if ev.get("geo") is None else ev["geo"] == ev["customer"]["home_geo"]
    if name == "txn.amount_pct_of_monthly_avg":
        return ev["amount"] * 100 // max(1, ev["customer"]["avg_monthly_out"])
    if t != "TRANSFER":
        return None
    if name == "counterparty.is_new":
        return cp.get("first_seen") is None
    if name == "counterparty.first_seen_days":
        fs = cp.get("first_seen")
        return None if fs is None else (ev["_dt"].date() - date.fromisoformat(fs)).days
    if name == "counterparty.confirmed_fraud":
        return cp.get("account_id") in s.fraud
    if name == "counterparty.mins_since_beneficiary_add":
        cid = ev["customer"]["id"]
        for e in reversed(s.history):
            if e["type"] == "BENEFICIARY_ADD" and e["customer"]["id"] == cid \
                    and e["beneficiary"]["account_id"] == cp.get("account_id"):
                return (ev["_t"] - e["_t"]) // 60
        return None
    return None
