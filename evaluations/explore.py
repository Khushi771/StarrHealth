"""Read the synthetic ZIP locally. Only aggregate statistics leave this module."""

import argparse
import hashlib
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pymupdf
from PIL import Image


def validate(index, gold, names):
    claim_ids = {row["claim_id"] for row in index}
    labelled = {row["claim_id"] for row in gold}
    if len(claim_ids) != len(index) or len(labelled) != len(gold):
        raise ValueError("Repeated claim ID")
    if not labelled <= claim_ids:
        raise ValueError("Gold claim absent from index")

    expected = Counter(
        f"claims/{row['claim_id']}/{filename}" for row in index for filename in row["files"]
    )
    actual = Counter(
        name for name in names if name.startswith("claims/") and not name.endswith("/")
    )
    if expected != actual or any(count != 1 for count in expected.values()):
        raise ValueError("Missing, extra or repeated claim files")
    return sorted(expected)


def inspect_claims(archive, paths):
    stats = Counter()
    files, pixels = set(), {}

    def record_page(image, claim_id):
        stats["pages"] += 1
        key = (image.size, hashlib.sha256(image.convert("RGB").tobytes()).digest())
        stats["repeated_pixels"] += key in pixels
        owners = pixels.setdefault(key, set())
        if claim_id in owners:
            stats["within"] += 1
        elif owners:
            stats["across"] += 1
        owners.add(claim_id)

    for path in paths:
        claim_id = path.split("/")[1]
        raw = archive.read(path)
        digest = hashlib.sha256(raw).digest()
        stats["repeated_files"] += digest in files
        files.add(digest)
        if path.lower().endswith(".pdf"):
            stats["pdf"] += 1
            with pymupdf.open(stream=raw, filetype="pdf") as doc:
                for page in doc:
                    stats["pdf_pages"] += 1
                    stats["text_pages"] += bool(page.get_text().strip())
                    pix = page.get_pixmap(dpi=96, colorspace=pymupdf.csRGB)
                    record_page(
                        Image.frombytes("RGB", (pix.width, pix.height), pix.samples), claim_id
                    )
        else:
            with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as image:
                stats[image.format] += 1
                record_page(image, claim_id)
    return stats


def distribution(values):
    return ", ".join(f"{key} × {n}" for key, n in sorted(Counter(values).items()))


def report(archive):
    index = json.loads(archive.read("claims_index.json"))
    gold = json.loads(archive.read("gold_set_20.json"))
    paths = validate(index, gold, archive.namelist())
    stats = inspect_claims(archive, paths)
    policies = []
    for name in sorted(archive.namelist()):
        if name.startswith("policies/") and name.endswith(".pdf"):
            with pymupdf.open(stream=archive.read(name), filetype="pdf") as doc:
                readable = sum(bool(p.get_text().strip()) for p in doc)
                policies.append(
                    f"- {name.split('/')[-1]} — {readable}/{len(doc)} pages contain text"
                )

    approvals = [g for g in gold if g["decision"] == "approve"]
    reduced = sum(g["payable_amount"] < g["total_billed"] for g in approvals)
    provisional = sum(g["decision"] == "query" and g["payable_amount"] > 0 for g in gold)
    return f"""# StarrHealth dataset profile

The index matches all {len(paths)} claim documents across {len(index)} claims. Claim IDs are unique within each input and all gold IDs appear in the index.

| Measurement | Result |
|---|---|
| Files per claim × number of claims | {distribution(len(c["files"]) for c in index)} |
| Claim files | {stats["pdf"]} PDFs, {stats["JPEG"]} JPEGs, {stats["PNG"]} PNGs |
| Total claim pages including photos | {stats["pages"]} |
| PDF pages with extractable text | {stats["text_pages"]} of {stats["pdf_pages"]} |
| Repeated files by SHA-256 | {stats["repeated_files"]} |
| Repeated RGB pages at matching dimensions | {stats["repeated_pixels"]} |
| Additional occurrences within the same claim | {stats["within"]} |
| First occurrences in another claim | {stats["across"]} |
| Claims with network flag in index | {sum("network" in c for c in index)} |
| Gold labels | {len(gold)} of {len(index)} |
| Decisions × count | {distribution(g["decision"] for g in gold)} |
| Rejected claims | {sum(g["decision"] == "reject" for g in gold)} |
| Approvals below billed amount | {reduced} of {len(approvals)} |
| Queries with positive payable | {provisional} |

## Policy text availability

{chr(10).join(policies)}

## Interpretation

The checks count occurrences after the first match. PDFs are rendered at 96 dpi and photos decoded at native resolution. Exact equality misses resized, recompressed and rephotographed bills. A matching page alone cannot establish fraud.

Text presence does not measure OCR accuracy. Benchmark image extraction separately from policy parsing. Treat absent network status as unknown. Keep decision classification separate from payable arithmetic and add synthetic rejection tests.
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", nargs="?", type=Path, default=Path("data/starr_claims_v1.zip"))
    with ZipFile(parser.parse_args().pack) as archive:
        print(report(archive), end="")
