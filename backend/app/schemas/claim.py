from datetime import date
from decimal import Decimal

from pydantic import BaseModel, NonNegativeInt, PositiveInt, field_validator

from app.core.gemini_constants import CATEGORIES, DOCUMENT_TYPES, FIELDS


class Page(BaseModel):
    page_number: PositiveInt
    document_type: str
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

    @field_validator("document_type")
    @classmethod
    def known_type(cls, value):
        if value not in DOCUMENT_TYPES:
            raise ValueError("Unknown document type")
        return value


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
            preferred = "bill" if field == "total_billed" else "discharge"
            candidates = [p for p in self.pages if getattr(p, field) is not None]
            source = next((p for p in candidates if p.document_type == preferred), None)
            if source is None and candidates:
                source = candidates[0]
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
