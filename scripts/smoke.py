"""Smoke test against a running MedRelay deployment.

Usage:  python scripts/smoke.py https://<your-app>.onrender.com
Exit code 0 when every check passes. Leaves the demo reset to the seed (Scenario 0).
The demo credentials are read from GET /api/v1/auth/demo-accounts (DEMO_MODE=true), as the login page does.
"""

from __future__ import annotations

import sys

import httpx

ACCOUNTS = [
    "admin@medrelay.demo",
    "officer@medrelay.demo",
    "pharmacist.a@medrelay.demo",
    "pharmacist.b@medrelay.demo",
    "warehouse@medrelay.demo",
    "auditor@medrelay.demo",
]


def main(base: str) -> int:
    base = base.rstrip("/")
    api = f"{base}/api/v1"
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, info: str = "") -> bool:
        results.append((name, ok, info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {info}")
        return ok

    with httpx.Client(timeout=60, follow_redirects=True) as c:
        r = c.get(f"{api}/health")
        check("1 health 200", r.status_code == 200, r.text[:160])

        r = c.get(f"{api}/auth/demo-accounts")
        passwords = {a["email"]: a["password"] for a in r.json()} if r.status_code == 200 else {}
        tokens: dict[str, str] = {}
        for email in ACCOUNTS:
            if email not in passwords:
                continue
            r = c.post(f"{api}/auth/login", json={"email": email, "password": passwords[email]})
            if r.status_code == 200:
                tokens[email] = r.json()["access_token"]
        check("2 six demo logins", len(tokens) == 6, f"{len(tokens)}/6")

        def h(email: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {tokens.get(email, '')}"}

        admin = "admin@medrelay.demo"
        officer = "officer@medrelay.demo"
        r = c.post(f"{api}/sim/reset", headers=h(admin))  # start from the seed
        check("0 reset to Scenario 0", r.status_code == 200, f"HTTP {r.status_code}")
        r = c.get(f"{api}/risks", params={"level": "CRITICAL"}, headers=h(admin))
        rows = r.json() if r.status_code == 200 else []
        ax = [x for x in rows if x["facility"].get("label") == "A" and x["medicine"].get("label") == "X"]
        check("3 CRITICAL includes Facility A x Medicine X", bool(ax), f"{len(rows)} critical rows")

        r = c.get(f"{api}/proposals", params={"status": "PROPOSED"}, headers=h(officer))
        props = r.json() if r.status_code == 200 else []
        ba = [
            p
            for p in props
            if p["from_facility"].get("label") == "B"
            and p["to_facility"].get("label") == "A"
            and p["medicine"].get("label") == "X"
        ]
        ok = check("4a proposal B->A for X exists", bool(ba), f"{len(props)} proposals")
        pid = ba[0]["id"] if ok else None
        if pid is not None:
            r = c.post(f"{api}/proposals/{pid}/approve", headers=h(officer))
            check("4b officer approves B->A", r.status_code == 200, f"HTTP {r.status_code}")
            r = c.get(f"{api}/transfers/{pid}/note.pdf", headers=h(officer))
            check("5 transfer note PDF", r.status_code == 200 and r.content[:4] == b"%PDF", f"{len(r.content)} bytes")
        else:
            check("4b officer approves B->A", False, "no proposal")
            check("5 transfer note PDF", False, "no proposal")

        r = c.get(f"{base}/")
        check("6 GET / returns the SPA", r.status_code == 200 and "<html" in r.text.lower(), f"HTTP {r.status_code}")

        r = c.post(f"{api}/sim/reset", headers=h(admin))
        after = c.get(f"{api}/proposals", params={"status": "PROPOSED"}, headers=h(officer))
        restored = pid is not None and after.status_code == 200 and any(p["id"] == pid for p in after.json())
        check("7 reset restores the seed", r.status_code == 200 and restored, f"HTTP {r.status_code}")

    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
