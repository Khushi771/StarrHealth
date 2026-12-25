"""Field priorities and matching thresholds for claim reconciliation."""

from app.core.gemini_constants import FIELDS

# Similar names still require officer review.
NAME_SIMILARITY_THRESHOLD = 0.85
BILL_FIELDS = ("total_billed", "hospital_name", "bill_number")
REVIEW_FIELDS = (*FIELDS, "age", "hospital_name", "bill_number", "procedure")
IDENTITY_FIELDS = frozenset({"patient_name", "age"})

AGE_TOLERANCE_YEARS = 1
MIN_AGE_DOCUMENT_TYPES = 2
DIAGNOSIS_ALIASES = {"catarat": "Cataract", "catarct": "Cataract"}
DIAGNOSIS_CODE_SUFFIX = r"\s*\(\s*([A-Z]\d{2}(?:\.[A-Z0-9]{1,4})?)\s*\)\s*$"
