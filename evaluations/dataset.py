"""Shared inputs for the 20-claim benchmark. Preserve file order for source references."""

import io
import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import pymupdf
from PIL import Image, ImageOps

DATA = Path("data")
PACK = DATA / "starr_claims_v1.zip"
CACHE = DATA / "ocr"
DPI = 180
EXPECTED_CLAIMS = 20
EXPECTED_PAGES = 92
FIELDS = ("patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed")


def cohort(archive: ZipFile) -> list[dict]:
    labels = json.loads(archive.read("gold_set_20.json"))
    ids = {row["claim_id"] for row in labels}
    index = json.loads(archive.read("claims_index.json"))
    rows = [row for row in index if row["claim_id"] in ids]
    if len(labels) != EXPECTED_CLAIMS or len(ids) != EXPECTED_CLAIMS:
        raise ValueError("Unexpected or duplicate gold IDs")
    if Counter(row["claim_id"] for row in rows) != Counter(ids):
        raise ValueError("Missing or duplicate indexed claims")
    files = [(row["claim_id"], name) for row in rows for name in row["files"]]
    if len(files) != EXPECTED_PAGES or len(set(files)) != EXPECTED_PAGES:
        raise ValueError("Unexpected or duplicate benchmark documents")
    return rows


def render_page(archive: ZipFile, claim: str, name: str) -> bytes:
    raw = archive.read(f"claims/{claim}/{name}")
    if name.lower().endswith(".pdf"):
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if len(doc) != 1:
                raise ValueError("Expected one page per benchmark file")
            return doc[0].get_pixmap(dpi=DPI).tobytes("png")
    with Image.open(io.BytesIO(raw)) as image:
        buffer = io.BytesIO()
        ImageOps.exif_transpose(image).save(buffer, format="PNG")
        return buffer.getvalue()

# Manually transcribed line amounts from three synthetic bills, excluding totals.
LINES = {
    ("CLM001", "scan_01.pdf"): [30000, 4800, 7200, 5300, 2800, 1200, 400, 250],
    ("CLM002", "scan_04.pdf"): [10800, 1600, 2400, 4500, 7000, 3600, 1200, 1200, 600],
    ("CLM003", "scan_03.pdf"): [108000, 4800, 7200, 11100, 4800, 1200, 1200, 400, 600],
}
