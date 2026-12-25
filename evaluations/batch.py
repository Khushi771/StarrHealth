"""Sequential synthetic benchmark. Stable job IDs prevent repeat charges on resume."""

import argparse
import fcntl
import json
import time
from datetime import UTC, datetime
from zipfile import ZipFile

import httpx

from evaluations.cache import save_json
from evaluations.dataset import DATA, PACK

OUTPUT = DATA / "evaluations" / "day2"
API = "http://127.0.0.1:8000"


def submit(client, archive, row):
    key = row["claim_id"]
    files = [("files", (name, archive.read(f"claims/{key}/{name}"))) for name in row["files"]]
    data = {"claim_id": f"day2-{key}", "policy_number": row["policy_number"]}
    start = time.monotonic()
    started = datetime.now(UTC).isoformat()
    url = (
        client.post("/api/claims/upload", data=data, files=files)
        .raise_for_status()
        .json()["status_url"]
    )
    while time.monotonic() - start < 1200:
        job = client.get(url).raise_for_status().json()
        if job["status"] in ("ready", "failed"):
            return dict(job=job, seconds=time.monotonic() - start, started=started)
        time.sleep(0.3)
    raise TimeoutError(key)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reverse-lane",
        type=int,
        choices=(0, 1),
        help="Assist a running forward scan with alternating rows from the end",
    )
    lane = parser.parse_args().reverse_lane
    OUTPUT.mkdir(parents=True, exist_ok=True)
    failures = 0
    with ZipFile(PACK) as archive, httpx.Client(base_url=API, timeout=60) as client:
        rows = json.loads(archive.read("claims_index.json"))
        if len(rows) != 60 or len({r["claim_id"] for r in rows}) != 60:
            raise ValueError("Expected 60 distinct synthetic claims")
        if lane is not None:
            rows = rows[::-1][lane::2]
        for row in rows:
            key = row["claim_id"]
            path = OUTPUT / f"{key}.json"
            # A forward and reverse scan can meet while a request is still in flight.
            with path.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if path.exists():
                    if lane is not None:
                        break
                    record = json.loads(path.read_text())
                else:
                    record = submit(client, archive, row)
                    save_json(path, record)
            job = record["job"]
            print(key, job["status"], job["error"], round(record["seconds"], 2), flush=True)
            if job["status"] == "failed":
                failures += 1
                if failures >= 3:
                    raise SystemExit("Paused after three failures. Inspect worker configuration.")
    if failures:
        raise SystemExit("Some claims failed")


if __name__ == "__main__":
    main()
