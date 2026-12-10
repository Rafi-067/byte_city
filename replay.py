"""Replay a practice night against the app in-process (or a URL: python replay.py night.json https://host)."""
import asyncio, json, sys
import httpx

path = sys.argv[1] if len(sys.argv) > 1 else "Night_Watch_Night_0.json"
night = json.load(open(path, encoding="utf-8"))

if len(sys.argv) > 2:
    client = httpx.AsyncClient(base_url=sys.argv[2], timeout=10)
else:
    import compiler
    import main
    # Night 0 rules, compiled by hand, so the replay works without an API key
    ato02 = {"when": {"all": [
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        {"fact": "counterparty.is_new", "op": "eq", "value": True},
        {"any": [{"fact": "event.amount", "op": "gte", "value": 50000},
                 {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]},
        "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True}, "stop": True}
    ato03 = {"when": {"all": [
        {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]},
        "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False}, "stop": False}
    for d in night["deliveries"]:
        ev = d["event"]
        rs = ev.get("config", {}).get("rules") or ev.get("rules")
        for r in (rs or {}).get("rules", []):
            compiler.CACHE[r["text"]] = ato03 if r["id"] == "R-ATO-03" else ato02
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t", timeout=10)


async def send(d):
    r = await client.post("/decide", json=d["event"])
    return d, r.status_code, r.json()


def diff(d, status, body):
    errs = []
    if status != d["status"]:
        errs.append(f"status {status} != {d['status']}")
    exp = d["body"]
    for k in ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "error"):
        if k in exp and body.get(k) != exp[k]:
            errs.append(f"{k}: got {body.get(k)} expected {exp[k]}")
    for k, v in exp.get("facts", {}).items():
        if body.get("facts", {}).get(k, "<absent>") != v:
            errs.append(f"facts.{k}: got {body.get('facts', {}).get(k, '<absent>')} expected {v}")
    for k in body.get("facts", {}):
        if k not in exp.get("facts", {}):
            errs.append(f"extra fact {k}")
    return errs


async def main_():
    ds, i, bad = night["deliveries"], 0, 0
    order = night["waves"][0]["order"] if night.get("waves") else []
    while i < len(ds):
        if ds[i]["wave"] == "seq":
            batch = [ds[i]]
            i += 1
        else:
            blk = ds[i].get("block")
            batch = []
            while i < len(ds) and ds[i]["wave"] != "seq" and ds[i].get("block") == blk:
                batch.append(ds[i])
                i += 1
            batch.sort(key=lambda d: order.index(d["event"]["seq"]) if d["event"]["seq"] in order else 0)
        tasks = []
        for d in batch:
            tasks.append(asyncio.create_task(send(d)))
            await asyncio.sleep(0.05 if len(batch) > 1 else 0)
        for d, status, body in await asyncio.gather(*tasks):
            e = diff(d, status, body)
            bad += bool(e)
            print(f"seq {d['event']['seq']:>3} {d['event']['type']:<14}", "OK" if not e else "FAIL " + "; ".join(e))
    print("ALL PASS" if not bad else f"{bad} deliveries differ")

asyncio.run(main_())
