"""Submit synthetic packets sequentially. Gold answers never enter the requests."""

import math
import time
from urllib.parse import urljoin, urlsplit

import httpx

from evaluations.dataset import FIELDS
from evaluations.metrics import DECISIONS

RESULT_KEYS = {"decision", "payable_amount", "claim_type", "fields", "fraud_flags"}


def amount(value):
    return type(value) in (int, float) and value >= 0 and math.isfinite(value)


def validate_result(result):
    if not isinstance(result, dict) or result.keys() != RESULT_KEYS:
        raise ValueError("Unexpected result keys")
    if result["decision"] not in DECISIONS or result["claim_type"] not in ("inpatient", "daycare"):
        raise ValueError("Invalid decision or claim type")
    if not amount(result["payable_amount"]):
        raise ValueError("Invalid payable amount")
    fields = result["fields"]
    if not isinstance(fields, dict) or fields.keys() != set(FIELDS):
        raise ValueError("Unexpected extraction fields")
    for key, value in fields.items():
        if value is None:
            continue
        valid = amount(value) if key == "total_billed" else isinstance(value, str)
        if not valid:
            raise ValueError(f"Invalid {key}")
    flags = result["fraud_flags"]
    if not isinstance(flags, list) or not all(
        isinstance(flag, str) and flag.strip() for flag in flags
    ):
        raise ValueError("Invalid fraud flags")
    return result


def poll(client, packet, timeout=660, interval=1):
    endpoint = str(client.base_url).rstrip("/") + "/api/eval/claims"
    deadline = time.monotonic() + timeout
    submission = client.post(endpoint, json=packet).raise_for_status().json()
    if not isinstance(submission, dict) or submission.keys() != {"status_url"}:
        raise ValueError("Unexpected submission response")
    location = submission["status_url"]
    if not isinstance(location, str) or not location.strip():
        raise ValueError("Missing status URL")
    url = urljoin(endpoint, location)
    if urlsplit(url)[:2] != urlsplit(endpoint)[:2]:
        raise ValueError("Unexpected status URL origin")
    while time.monotonic() < deadline:
        response = client.get(url).raise_for_status().json()
        if not isinstance(response, dict) or response.keys() != {"status", "result"}:
            raise ValueError("Unexpected status response")
        status = response["status"]
        if status == "ready":
            return validate_result(response["result"])
        if status == "failed":
            raise ValueError("Claim processing failed")
        if status not in ("queued", "processing") or response["result"] is not None:
            raise ValueError("Invalid pending status")
        time.sleep(interval)
    raise TimeoutError("Claim timed out")


def run_live(endpoint, index, inputs):
    packets = []
    for row in index:
        key = row["claim_id"]
        item = inputs[key]
        urls = item["files"]
        if (
            type(item["network"]) is not bool
            or not isinstance(urls, list)
            or len(urls) != len(row["files"])
            or not all(urlsplit(u).scheme in ("http", "https") for u in urls)
        ):
            raise ValueError(f"Invalid file URLs or network flag for {key}")
        packets.append(
            dict(
                claim_id=key,
                policy_number=row["policy_number"],
                files=urls,
                network=item["network"],
            )
        )

    predictions, seconds, failures = {}, {}, {}
    with httpx.Client(base_url=endpoint, timeout=90) as client:
        for packet in packets:
            key = packet["claim_id"]
            start = time.monotonic()
            try:
                predictions[key] = poll(client, packet)
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError) as exc:
                # Never log URLs, response bodies, or document contents.
                failures[key] = str(exc) if type(exc) is ValueError else type(exc).__name__
                if isinstance(exc, httpx.HTTPStatusError):
                    failures[key] = f"HTTP {exc.response.status_code}"
                predictions[key] = None
            seconds[key] = time.monotonic() - start
    return predictions, seconds, failures
