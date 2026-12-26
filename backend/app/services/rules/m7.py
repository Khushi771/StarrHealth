"""2027 endorsement. Only admission selects the rules, including on retries."""

import json
import os
import re
from datetime import date
from decimal import Decimal

from app.services.reconciliation import normalized

EFFECTIVE = date(2027, 1, 1)
VERSION = "starr-2027-01"
NON_NETWORK = Decimal("0.15")
MAX_COPAY = Decimal("0.30")
DAYCARE = re.compile(r"\bday[\s\u2010-\u2015-]+care\b", re.I)
PROCEDURES = re.compile(
    r"\b(cataract|phacoemulsification|(?:ha?emo)?dialysis|chemotherapy|lithotripsy|"
    r"tonsillectomy|endoscop(?:y|ic)|colonoscopy|gastroscopy|bronchoscopy|cystoscopy)\b"
)


def policy_terms(clinical):
    """Map covered procedures to the wording used by waiting periods and limits."""
    if re.search(r"\bphacoemulsification\b", clinical):
        clinical += " cataract"
    if re.search(r"\blithotripsy\b", clinical):
        clinical += " kidney stones"
    return clinical


def hospital_network(hospital):
    if not hospital:
        return None
    directory = json.loads(os.getenv("HOSPITAL_NETWORK_JSON") or "{}")
    return next(
        (
            value
            for name, value in directory.items()
            if type(value) is bool and normalized(name) == normalized(hospital)
        ),
        None,
    )


def is_daycare(packet):
    if packet.admission_date and packet.admission_date == packet.discharge_date:
        return True
    return any(
        page.document_type == "discharge"
        and not page.duplicate_of
        and any(
            DAYCARE.search(value or "")
            for value in (page.stay_label, page.subtype, page.procedure, page.diagnosis)
        )
        for page in packet.pages
    )


def check_daycare(packet, clinical, evidence, review):
    if not PROCEDURES.search(clinical) or evidence.listed_day_care is False:
        review.append("M7 Verify procedure against day-care list")
    if (evidence.stay_hours is not None and evidence.stay_hours >= 24) or (
        packet.discharge_date and (packet.discharge_date - packet.admission_date).days > 1
    ):
        review.append("M7 Day-care label conflicts with stay duration")
    return evidence.model_copy(update={"listed_day_care": True})


def apply_network(rate, network, review):
    if network is None:
        review.append("M7 Confirm hospital network before settlement")
    return min(MAX_COPAY, rate + (NON_NETWORK if network is False else Decimal(0)))
