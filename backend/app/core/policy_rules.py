"""Reviewed against page 1 of the three synthetic Starr policy wordings."""

from dataclasses import dataclass
from decimal import Decimal

RULES_VERSION = "inpatient-v1"
PAISE = Decimal("0.01")
INITIAL_WAIT_DAYS = 30
SPECIFIC_WAIT_YEARS = 2
SPECIFIC_CONDITIONS = (
    "cataract",
    "inguinal hernia",
    "knee replacement",
    "hysterectomy",
    "kidney stones",
    "kidney stone",
)
PRORATED = {"nursing", "doctor", "surgeon", "anaesthetist", "ot"}
NON_PAYABLE = (
    "admission kit",
    "toiletries",
    "attendant charges",
    "documentation charges",
    "gloves",
    "diet charges for attendant",
    "attendant diet",
    "telephone charges",
    "cosmetic charges",
)
NORMAL_ROOMS = {"normal", "normal room", "single room", "general ward", "private room", "ward"}
ICU_ROOMS = {"icu", "intensive care unit"}


@dataclass(frozen=True)
class Plan:
    sha256: str
    room: Decimal
    icu: Decimal
    cataract: int
    copay: Decimal
    relative: bool = False
    minimum_age: int = 0

    def daily_limit(self, insured: Decimal, intensive: bool) -> Decimal:
        limit = self.icu if intensive else self.room
        return limit * insured if self.relative else limit


PLANS = {
    "FAMILY": Plan(
        "1baf9d448160f68441b734b81f5ee22277abe59d14b857eec0269106755f7c75",
        Decimal(6000),
        Decimal(12000),
        35000,
        Decimal(0),
    ),
    "SENIOR": Plan(
        "e4a4ec066bc165906cb6a313d0861e6636d47dce48e3e6e0d38975649a6832f6",
        Decimal(5000),
        Decimal(10000),
        30000,
        Decimal("0.20"),
    ),
    "SMART": Plan(
        "18bb2133f007adb06f827a7abf31a8015c75c109ad0ed9d014392ecb0f86c3b9",
        Decimal("0.01"),
        Decimal("0.02"),
        40000,
        Decimal("0.10"),
        relative=True,
        minimum_age=61,
    ),
}
