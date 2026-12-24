"""Compare raw OCR coverage on the synthetic benchmark only."""

import argparse
import base64
import hashlib
import json
import os
import re
import time
from collections import Counter
from statistics import median
from zipfile import ZipFile

import httpx
from dotenv import dotenv_values

from evaluations.cache import save_json
from evaluations.dataset import CACHE, FIELDS, LINES, PACK, cohort, render_page

GOOGLE_URL = "https://vision.googleapis.com/v1/images:annotate"
MISTRAL_URL = "https://api.mistral.ai/v1/ocr"
MODEL = "mistral-ocr-2512"
KEYS = {"google-vision": "GOOGLE_VISION_API_KEY", MODEL: "MISTRAL_API_KEY"}
TIMEOUT_SECONDS = 90


def recognize(client, provider, key, png):
    encoded = base64.b64encode(png).decode("ascii")
    if provider == "google-vision":
        request = {"image": {"content": encoded}, "features": [{"type": "DOCUMENT_TEXT_DETECTION"}]}
        response = client.post(GOOGLE_URL, headers={"X-Goog-Api-Key": key}, json={"requests": [request]})
        page = response.raise_for_status().json()["responses"][0]
        if "error" in page:
            raise ValueError("Vision page error")
        return page.get("fullTextAnnotation", {}).get("text", "")

    document = {"type": "image_url", "image_url": "data:image/png;base64," + encoded}
    response = client.post(MISTRAL_URL, headers={"Authorization": f"Bearer {key}"}, json={"model": MODEL, "document": document})
    return response.raise_for_status().json()["pages"][0]["markdown"]


def amounts(text):
    text = re.sub(r"(?<=\d),[ \t]+(?=\d{3}\b)", ",", text)
    pattern = r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.00(?!\d)"
    return Counter(int(value[:-3].replace(",", "")) for value in re.findall(pattern, text))


def contains(field, value, text):
    if field == "total_billed":
        return value in amounts(text)
    if field.endswith("_date"):
        return bool(re.search(rf"(?<!\d){re.escape(value)}(?!\d)", text))
    words = re.findall(r"\w+", value.casefold())
    return bool(re.search(r"\b" + r"\W+".join(words) + r"\b", text.casefold()))


def score(gold, pages):
    hits = Counter()
    for row in gold:
        texts = [text for (claim, _), text in pages.items() if claim == row["claim_id"]]
        for field in FIELDS:
            hits[field] += any(contains(field, row[field], text) for text in texts)
    lines = sum((Counter(expected) & amounts(pages[file])).total() for file, expected in LINES.items())
    return dict(hits), hits.total(), lines


def run(provider, key):
    folder = CACHE / provider
    folder.mkdir(parents=True, exist_ok=True)
    pages = {}
    times = []
    with ZipFile(PACK) as archive, httpx.Client(timeout=TIMEOUT_SECONDS) as client:
        for row in cohort(archive):
            claim = row["claim_id"]
            for name in row["files"]:
                png = render_page(archive, claim, name)
                path = folder / f"{claim}-{name}-{hashlib.sha256(png).hexdigest()}.json"
                if path.exists():
                    record = json.loads(path.read_text())
                else:
                    start = time.monotonic()
                    text = recognize(client, provider, key, png)
                    record = {"text": text, "seconds": time.monotonic() - start}
                    save_json(path, record)
                pages[claim, name] = record["text"]
                times.append(record["seconds"])
        gold = json.loads(archive.read("gold_set_20.json"))
    fields, total, lines = score(gold, pages)
    print(provider, fields, f"coverage {total}/100, bill amounts {lines}/26, median {median(times):.2f}s/page")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=KEYS)
    provider = parser.parse_args().provider
    variable = KEYS[provider]
    key = os.getenv(variable) or dotenv_values(".env").get(variable)
    if not key:
        parser.error(f"Missing {variable}")
    try:
        run(provider, key)
    except httpx.HTTPStatusError as exc:
        parser.error(f"{provider} returned HTTP {exc.response.status_code}")
    except (httpx.RequestError, ValueError, KeyError, IndexError) as exc:
        parser.error(f"{provider} failed ({type(exc).__name__}). Completed pages are cached.")


if __name__ == "__main__":
    main()
