import asyncio, random, httpx, main
C = {"id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"}
def ts(m): return f"2026-12-10T23:{m:02d}:00+06:00"
base = lambda s, t, m: {"session_id": "B", "seq": s, "type": t, "ts": ts(m), "received_at": ts(m)}
start = {**base(1, "SESSION_START", 0), "config": {"night_start": ts(0), "night_end": ts(59), "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
  "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000}],
  "rules": {"version": "v", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []}}}
def tr(s): return {**base(s, "TRANSFER", s), "customer": C, "account_id": "A-1", "amount": 9000, "rail": "NPSB", "device_id": "D", "geo": "Dhaka",
  "counterparty": {"account_id": "X-9", "bank": "b", "name": "n", "first_seen": None}}
async def go():
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t", timeout=20)
    await c.post("/decide", json=start)
    seqs = list(range(2, 32)); random.shuffle(seqs)
    rs = await asyncio.gather(*[c.post("/decide", json=tr(s)) for s in seqs])
    out = {s: r.json() for s, r in zip(seqs, rs)}
    ok = [s for s in sorted(out) if out[s]["decision"] == "APPROVE"]
    print("approved", len(ok), "first decline seq", min(s for s in out if out[s]["decision"] == "DECLINE"),
          "final bal", out[31]["balance_after"], "reasons", {tuple(out[s]["reason_codes"]) for s in out})
asyncio.run(go())
