from datetime import date
from decimal import Decimal

from pydantic import BaseModel, PositiveInt

from app.core.gemini import FIELDS


class Charge(BaseModel):
    description: str
    amount: Decimal | None
    page: PositiveInt


class Extraction(BaseModel):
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
