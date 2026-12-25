"""Run inside the disposable worker container created by check_install.py."""

import asyncio
import json
import re
import time

import httpx

from app.core.gemini import worker_settings
from app.core.gemini_constants import EXTRACTION_VERSION
from app.db.connection import create_pool
from tests.test_fraud import png
from tests.test_m7 import packet


async def resume_fixture():
    # Simulate a worker restart after both external responses were saved.
    claim, policy = packet(plan="SENIOR")
    checkpoints = dict(
        policy=policy.model_dump(mode="json"),
        extraction=dict(
            model=worker_settings().model,
            extraction_version=EXTRACTION_VERSION,
            extraction=claim.model_dump(mode="json"),
            usage={},
            deduplication={},
        ),
    )
    pool = await create_pool()
    try:
        changed = await pool.execute(
            """
            UPDATE claim_jobs SET checkpoints=$1,status='queued',error=NULL,finished_at=NULL,
            available_at=now() WHERE claim_id='INSTALL' AND error='missing_key'
        """,
            json.dumps(checkpoints),
        )
        assert changed == "UPDATE 1"
    finally:
        await pool.close()


def wait_for(client, status):
    for _ in range(60):
        result = client.get("/api/claims/INSTALL").raise_for_status().json()
        if result["status"] == status:
            return result
        time.sleep(0.5)
    raise AssertionError(f"Expected {status}, got {result['status']} ({result['error']})")


with httpx.Client(base_url="http://frontend:8080", timeout=15) as client:
    html = client.get("/").raise_for_status().text
    for asset in re.findall(r'"/assets/[^"]+"', html):
        client.get(asset.strip('"')).raise_for_status()
    assert client.get("/api/claims").json()["total"] == 0
    assert client.post("/api/eval/claims", json={}).status_code == 404
    files = [("files", (name, png(), "image/png")) for name in ("bill.png", "summary.png")]
    response = client.post(
        "/api/claims/upload",
        data=dict(claim_id="INSTALL", policy_number="P", network="false"),
        files=files,
    )
    assert response.status_code == 202
    assert wait_for(client, "failed")["error"] == "missing_key"
    asyncio.run(resume_fixture())
    ruling = wait_for(client, "ready")["result"]["adjudication"]
    assert ruling["claim_type"] == "daycare" and ruling["payable_amount"] == "35000.00"
    assert client.get("/api/claims/INSTALL/pages/1").content.startswith(b"\x89PNG")
    assert client.get("/api/claims/metrics/summary").json()["ready"] == 1
    assert (
        client.get("/api/claims/INSTALL/audit").json()["events"][-1]["event_type"]
        == "recommendation_ready"
    )
    print("Frontend, API, upload, worker, M7 pricing and audit passed.")
