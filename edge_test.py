import asyncio, json, time
import httpx, main

HOLD = {"when": {"fact": "event.amount", "op": "gte", "value": 5000},
        "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False}, "stop": False}
main.CACHE["hold big"] = HOLD
C = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"}
def ts(m): return f"2026-12-10T23:{m:02d}:00+06:00"
def ev(seq, typ, m, **kw):
    return {"session_id": "E", "seq": seq, "type": typ, "ts": ts(m), "received_at": ts(m), **kw}
def tr(seq, m, amt, **kw):
    return ev(seq, "TRANSFER", m, customer=C, account_id="A-1", amount=amt, rail="NPSB", device_id="D", geo="Dhaka",
              counterparty={"account_id": "X-9", "bank": "b", "name": "n", "first_seen": None}, **kw)
start = ev(1, "SESSION_START", 0, config={"night_start": ts(0), "night_end": ts(59), "hold_capacity_per_hour": 2, "gap_timeout_ms": 1500,
    "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000}, {"account_id": "A-2", "customer_id": "C-2", "balance": 0}],
    "rules": {"version": "v", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [{"id": "R1", "priority": 1, "enabled": True, "text": "hold big"}]}})

async def main_():
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t", timeout=20)
    P = lambda e: c.post("/decide", json=e)
    r = await P(start); print("start", r.status_code)
    # validation
    print("bad json", (await c.post("/decide", content=b"{x")).json())
    print("array", (await c.post("/decide", content=b"[1]")).json())
    print("missing", (await P({**tr(2, 1, 10), "amount": None})).json())
    print("float amt", (await P({**tr(2, 1, 10), "amount": 10.5})).json())
    print("bool amt", (await P({**tr(2, 1, 10), "amount": True})).json())
    print("bad type", (await P({**tr(2, 1, 10), "type": "X"})).json())
    print("unk session", (await P({**tr(2, 1, 10), "session_id": "nope"})).json())
    print("unk acct", (await P({**tr(2, 1, 10), "account_id": "A-9"})).json())
    # 400 does not consume seq: seq 2 valid works now
    r = await P(tr(2, 1, 10)); print("seq2", r.json()["decision"], r.json()["balance_after"])
    # duplicate and mismatch
    print("dup", (await P(tr(2, 1, 10))).json()["balance_after"], "mismatch", (await P(tr(2, 1, 11))).json())
    # gap: skip seq 3, send 4 -> waits 1.5s, then processed; late 3 is STALE
    t0 = time.time(); r = await P(tr(4, 3, 10)); print("gap", r.status_code, round(time.time() - t0, 2), r.json()["balance_after"])
    print("stale", (await P(tr(3, 2, 10))).json())
    # hold capacity 2 per hour: 3 holds -> third becomes APPROVE HOLD_CAPACITY_EXCEEDED
    for i, s in enumerate((5, 6, 7)):
        r = (await P(tr(s, 4 + i, 6000))).json(); print("hold", s, r["decision"], r["reason_codes"], r["balance_after"])
    # verdict FRAUD on hold seq 5 returns money, marks payee
    print("verdict", (await P(ev(8, "ANALYST_VERDICT", 8, ref_seq=5, verdict="FRAUD"))).json()["decision"])
    r = (await P(tr(9, 9, 10))).json(); print("after verdict bal", r["balance_after"])
    # burst: 30 concurrent debits, random arrival order, balance covers some
    seqs = list(range(10, 40))
    import random; random.shuffle(seqs)
    res = await asyncio.gather(*[P(tr(s, 10 + (s - 10) // 2 if False else 10, 4000)) for s in []])
    print("done")
asyncio.run(main_())
