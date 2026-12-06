"""End-to-end smoke test against a RUNNING stack (docker compose up -d, or uvicorn locally).

    python scripts/smoke_test.py [http://localhost:8000]

Uses only the standard library. Exit code 0 = all checks passed.
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
failures = 0


def call(method: str, path: str, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


for _ in range(30):  # wait for bootstrap (seed + model training)
    try:
        if call("GET", "/health")[0] == 200:
            break
    except OSError:
        pass
    time.sleep(2)
st, h = call("GET", "/health")
check("health", st == 200 and h["status"] == "ok", str(h))

st, products = call("GET", "/products")
check("products seeded", st == 200 and len(products) >= 6, f"({len(products or [])} products)")
pid = products[0]["id"]

st, series = call("GET", f"/products/{pid}/price-history?days=30")
check("price history, 3 platforms", st == 200 and {s["platform"] for s in series} == {"Shopee", "Lazada", "TikTok Shop"})
check("30-day points", all(len(s["points"]) >= 50 for s in series))

st, sent = call("GET", f"/products/{pid}/sentiment")
check("all reviews scored", st == 200 and sent["total"] > 0 and sent["total"] == sent["scored"], str(sent and sent["counts"]))

st, kw = call("GET", f"/products/{pid}/keywords")
check("keywords", st == 200 and len(kw["praise"]) > 0)

st, al = call("GET", "/alerts")
check("alerts endpoint", st == 200 and isinstance(al, list), f"({len(al or [])} alerts)")

st, item = call("GET", "/mock/items/shopee-MBH-001-1")
check("mock storefront (may be 429/503 by design)", st in (200, 429, 503))

st, _ = call("POST", "/scan")
check("trigger scan accepted", st in (202, 409))
report = None
for _ in range(60):
    time.sleep(2)
    st, status = call("GET", "/scan/status")
    if st == 200 and not status["running"] and status["last_report"]:
        report = status["last_report"]
        break
check("scan finished", report is not None, str(report))
if report:
    check("scan crawled listings despite random 429/503", report["ok"] >= report["targets"] * 0.9,
          f"ok={report['ok']}/{report['targets']} failed={report['failed']}")

print("\nALL PASSED" if not failures else f"\n{failures} CHECK(S) FAILED")
sys.exit(1 if failures else 0)
