"""Submit synthetic packets sequentially. Gold answers never enter the requests."""

import time
from urllib.parse import urljoin, urlsplit

import httpx


def poll(client, packet, timeout=180, interval=1):
    endpoint = str(client.base_url).rstrip("/") + "/api/eval/claims"
    deadline = time.monotonic() + timeout
    submission = client.post(endpoint, json=packet).raise_for_status().json()
    url = urljoin(endpoint, submission["status_url"])
    if urlsplit(url)[:2] != urlsplit(endpoint)[:2]:
        raise ValueError("Unexpected status URL origin")
    while time.monotonic() < deadline:
        response = client.get(url).raise_for_status().json()
        status = response["status"]
        if status == "ready":
            result = response["result"]
            if not isinstance(result, dict) or not isinstance(result.get("fields"), dict):
                raise ValueError("Malformed claim result")
            return result
        if status not in ("queued", "processing"):
            raise ValueError("Claim failed or returned unknown status")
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

    predictions, seconds = {}, {}
    with httpx.Client(base_url=endpoint, timeout=30) as client:
        for packet in packets:
            key = packet["claim_id"]
            start = time.monotonic()
            try:
                predictions[key] = poll(client, packet)
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
                predictions[key] = None
            seconds[key] = time.monotonic() - start
    return predictions, seconds
