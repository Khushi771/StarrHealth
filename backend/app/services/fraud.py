"""Compare original bill pages only. A match requests review, never rejection."""

import hashlib
import io
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from PIL import Image

from app.core.fraud_constants import MAX_HASH_DISTANCE, MIN_BILL_ID_LENGTH, UNKNOWN_VALUES
from app.services.deduplication import pixel_digest


def normalize(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    return "".join(c for c in text if c.isalnum() or unicodedata.category(c).startswith("M"))


def visual_hash(png: bytes) -> int:
    with Image.open(io.BytesIO(png)) as image:
        small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        value = 0
        for y in range(8):
            for x in range(8):
                value = (value << 1) | (small.getpixel((x, y)) > small.getpixel((x + 1, y)))
        return value


@dataclass(frozen=True)
class Bill:
    page: int
    visual: int
    date: str | None
    amount: str | None


def fingerprints(pages, images):
    keys = {}
    for page in pages:
        if page["document_type"] != "bill" or page.get("duplicate_of"):
            continue
        number = page["page_number"]
        image = images[number - 1]
        bill = Bill(
            number, visual_hash(image), page.get("discharge_date"), page.get("total_billed")
        )
        keys.setdefault(("pixels", pixel_digest(image)), bill)
        hospital = normalize(page.get("hospital_name"))
        identifier = normalize(page.get("bill_number"))
        if not hospital or hospital in UNKNOWN_VALUES or identifier in UNKNOWN_VALUES:
            continue
        if len(identifier) < MIN_BILL_ID_LENGTH or not any(c.isdigit() for c in identifier):
            continue
        digest = hashlib.sha256(f"{hospital}|{identifier}".encode()).digest()
        keys.setdefault(("hospital_bill", digest), bill)
    return keys


def match_reason(kind, bill, previous):
    if kind == "pixels":
        return "identical_pixels"
    if bill.date and bill.date == previous["stay_end"] and bill.amount is not None:
        if Decimal(bill.amount) == previous["amount"]:
            return "hospital_bill_date_amount"
    # Similar layouts alone are common across invoices from the same hospital.
    if bill.date and previous["stay_end"] and bill.date != previous["stay_end"]:
        return None
    if (bill.visual ^ int(previous["visual"])).bit_count() <= MAX_HASH_DISTANCE:
        return "hospital_bill_similar_image"
    return None
