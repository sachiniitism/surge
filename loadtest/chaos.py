"""Failure drills against the running docker compose stack.

    python loadtest/chaos.py redis-down-release
    python loadtest/chaos.py redis-flush

Run from the project root (it shells out to `docker compose`).
"""

import subprocess
import sys
import time
import uuid
from collections.abc import Callable

import httpx

BASE = "http://localhost:8080"

def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], check=True, capture_output=True)

def reserve(client: httpx.Client, pool_id: str, who: str) -> httpx.Response:
    return client.post(
        f"/pools/{pool_id}/reserve",
        json={"requester_id": who},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )

def available(client: httpx.Client, pool_id: str) -> int | None:
    try:
        resp = client.get(f"/pools/{pool_id}/availability")
        return resp.json()["available"] if resp.status_code == 200 else None
    except (httpx.HTTPError, ValueError, KeyError):
        return None

def wait_for(check: Callable[[], bool], timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return True
        time.sleep(2)
    return False

def redis_down_release(client: httpx.Client) -> bool:
    """Releases must succeed while Redis is down, and the units must come
    back by themselves once it returns."""
    pool = client.post("/pools", json={"name": "drill", "capacity": 3}).json()["id"]
    ids = []
    for i in range(3):
        resp = reserve(client, pool, f"drill-{i}")
        assert resp.status_code == 201, resp.text
        ids.append(resp.json()["id"])
    print("reserved 3 of 3; stopping Redis...")

    compose("stop", "redis")
    try:
        codes = [client.post(f"/reservations/{i}/release").status_code for i in ids]
    finally:
        compose("start", "redis")
    print(f"release status codes while Redis was down: {codes}")

    print("Redis restarted; waiting up to 90s for the outbox to return the units...")
    recovered = wait_for(lambda: available(client, pool) == 3, 90)
    print(f"units back in the pool: {recovered}")
    return all(code == 200 for code in codes) and recovered

def redis_flush(client: httpx.Client) -> bool:
    """Wiping every Redis counter must be repaired from Postgres, with the
    right number of units, and without overselling."""
    pool = client.post("/pools", json={"name": "drill", "capacity": 5}).json()["id"]
    for i in range(2):
        assert reserve(client, pool, f"drill-{i}").status_code == 201
    print("reserved 2 of 5; flushing Redis...")

    compose("exec", "-T", "redis", "redis-cli", "flushall")
    during = reserve(client, pool, "drill-during-outage")
    print(f"reserve while counters are gone: {during.status_code} (not 201 is correct)")

    print("waiting up to 120s for the reconciler to rebuild the counter...")
    healed = wait_for(lambda: available(client, pool) == 3, 120)
    print(f"counter rebuilt to exactly 3: {healed}")
    return during.status_code != 201 and healed

DRILLS = {"redis-down-release": redis_down_release, "redis-flush": redis_flush}

def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in DRILLS:
        sys.exit(f"usage: python loadtest/chaos.py [{' | '.join(DRILLS)}]")
    with httpx.Client(base_url=BASE, timeout=30) as client:
        ok = DRILLS[sys.argv[1]](client)
    print("RESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()