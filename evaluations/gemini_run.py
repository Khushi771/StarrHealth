"""Direct image-to-JSON benchmark. Only synthetic images and instructions go to Google."""

import argparse
import hashlib
import json
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import httpx
from dotenv import dotenv_values

from backend.app.core.gemini import GeminiSettings
from backend.app.core.gemini import payload as payload
from backend.app.core.gemini_constants import GEMINI_URL
from evaluations.cache import save_json
from evaluations.dataset import CACHE, PACK, cohort, render_page

SETTINGS = GeminiSettings.from_env({**dotenv_values(".env"), **os.environ})
MODEL = SETTINGS.model
OUTPUT = CACHE / MODEL


def extract(client, body, model):
    for attempt in range(4):
        start = time.monotonic()
        response = client.post(GEMINI_URL.format(model=model), json=body)
        seconds = time.monotonic() - start
        if response.status_code == 429 and "limit: 0," in response.text:
            raise RuntimeError(f"No generation quota for {model}. Check AI Studio project limits.")
        if response.status_code == 429 and attempt < 3:
            print("Rate limited, waiting", flush=True)
            time.sleep(30)
            continue
        if not response.is_success:
            raise RuntimeError(f"Gemini HTTP {response.status_code}")
        result = response.json()
        content = result["candidates"][0]["content"]["parts"]
        return {
            "result": json.loads(content[-1]["text"]),
            "seconds": seconds,
            "usage": result["usageMetadata"],
            "version": result["modelVersion"],
        }


def save(client, body, model, path, digest, files):
    record = extract(client, body, model)
    record.update(digest=digest, files=files)
    save_json(path, record)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=[MODEL], default=MODEL)
    model = parser.parse_args().model
    key = os.getenv("GEMINI_KEY") or dotenv_values(".env").get("GEMINI_KEY")
    if not key:
        raise SystemExit("Set GEMINI_KEY in .env")
    OUTPUT.mkdir(exist_ok=True, parents=True)
    with (
        zipfile.ZipFile(PACK) as archive,
        httpx.Client(headers={"x-goog-api-key": key}, timeout=SETTINGS.timeout_seconds) as client,
        ThreadPoolExecutor(3) as pool,
    ):
        pending = []
        for i, row in enumerate(cohort(archive), 1):
            claim = row["claim_id"]
            images = [render_page(archive, claim, name) for name in row["files"]]
            body = payload(images)
            digest = hashlib.sha256(json.dumps(body).encode()).hexdigest()
            path = OUTPUT / f"{claim}.json"
            if path.exists():
                if json.loads(path.read_text())["digest"] != digest:
                    raise ValueError("Input changed. Archive previous results before rerunning.")
                continue
            pending.append(pool.submit(save, client, body, model, path, digest, row["files"]))
            if len(pending) == 1 and i == 1:
                pending.pop().result()
            elif len(pending) >= 3:
                pending.pop(0).result()
        for job in pending:
            job.result()


if __name__ == "__main__":
    main()
