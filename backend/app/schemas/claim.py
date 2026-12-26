import re
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, NonNegativeInt, PositiveInt, field_validator

from app.core.gemini_constants import CATEGORIES, DOCUMENT_TYPES, FIELDS, PAGE_TEXT_FIELDS
from app.core.reconciliation_constants import BILL_FIELDS


class EligibilityFact(BaseModel):
    field: str
    value: str
    quote: str


class Page(BaseModel):
    eligibility: list[EligibilityFact] = []
    page_number: PositiveInt
    duplicate_of: PositiveInt | None = None
    document_type: str
    stay_label: str | None = None
    subtype: str | None = None
    patient_name: str | None = None
    age: NonNegativeInt | None = None
    hospital_name: str | None = None
    bill_number: str | None = None
    admission_date: date | None = None
    discharge_date: date | None = None
    diagnosis: str | None = None
    procedure: str | None = None
    room_type: str | None = None
    daily_room_rent: Decimal | None = None
    days: NonNegativeInt | None = None
    total_billed: Decimal | None = None

    @field_validator(*PAGE_TEXT_FIELDS, mode="before")
    @classmethod
    def empty_as_missing(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("eligibility", mode="before")
    @classmethod
    def recorded_facts(cls, value):
        # The provider checks every field. Store only the observations it found.
        if isinstance(value, dict):
            return [
                dict(field=key, value=item.get("value", ""), quote=item.get("quote", ""))
                for key, item in value.items()
                if item is not None
            ]
        return value

    @field_validator("document_type")
    @classmethod
    def known_type(cls, value):
        if value not in DOCUMENT_TYPES:
            raise ValueError("Unknown document type")
        return value


def preferred_document(field: str) -> str:
    return "bill" if field in BILL_FIELDS else "discharge"


def comparable_source(page: Page, field: str) -> bool:
    # Discharge summaries may carry the inpatient registration ID instead of an invoice.
    if (
        field == "bill_number"
        and page.document_type == "discharge"
        and re.fullmatch(r"IP[- ]?\d+", (page.bill_number or "").strip(), re.IGNORECASE)
    ):
        return False
    # A lab or pharmacy receipt is not the admitting hospital's final invoice.
    if field in BILL_FIELDS:
        return page.document_type in {"bill", "discharge"}
    return True


def select_page(pages: list[Page], field: str) -> Page | None:
    """Prefer the authoritative document, then the hospital bill for stay dates."""
    preferred = preferred_document(field)
    fallback = None
    for page in pages:
        if page.duplicate_of is not None or getattr(page, field) is None:
            continue
        if not comparable_source(page, field):
            continue
        if page.document_type == preferred:
            return page
        if fallback is None or (
            field in ("admission_date", "discharge_date")
            and page.document_type == "bill"
            and fallback.document_type != "bill"
        ):
            fallback = page
    return fallback


class Charge(BaseModel):
    category: str = "other"

    @field_validator("category")
    @classmethod
    def known_category(cls, value):
        if value not in CATEGORIES:
            raise ValueError("Unknown charge category")
        return value

    description: str
    amount: Decimal | None
    page: PositiveInt


class PageExtraction(BaseModel):
    pages: list[Page]
    lines: list[Charge]

    def consolidate(self, count: int) -> "Extraction":
        if [page.page_number for page in self.pages] != list(range(1, count + 1)):
            raise ValueError("Expected exactly one observation per page in input order")
        if any(
            line.page > count or self.pages[line.page - 1].document_type != "bill"
            for line in self.lines
        ):
            raise ValueError("Charges must reference a bill page")

        values, sources = {}, {}
        for field in FIELDS:
            source = select_page(self.pages, field)
            values[field] = getattr(source, field, None)
            sources[field] = source.page_number if source else None
        return Extraction(**values, sources=sources, pages=self.pages, lines=self.lines)


class Extraction(BaseModel):
    pages: list[Page] = []

    patient_name: str | None
    admission_date: date | None
    discharge_date: date | None
    diagnosis: str | None
    total_billed: Decimal | None
    sources: dict[str, PositiveInt | None]
    lines: list[Charge]

    def validate_pages(self, count: int) -> None:
        for field in FIELDS:
            page = self.sources.get(field)
            if page is None and getattr(self, field) is not None:
                raise ValueError("Missing field evidence")
            if page is not None and page > count:
                raise ValueError("Unknown source page")
        if any(line.page > count for line in self.lines):
            raise ValueError("Unknown bill page")
