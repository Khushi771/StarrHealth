# Direct Gemini extraction versus OCR

Gemini 3.1 Flash-Lite returned structured JSON for all 20 labelled synthetic claims (92 pages). Use direct extraction as the next prototype for synthetic claims, with independent arithmetic, date and diagnosis checks.  Real claims require separate residency approval.

## Read the columns differently

The first three columns measure whether an expected value appears anywhere in OCR text. Gemini selected a single value per field from the whole packet. Names and diagnoses use case-insensitive token equality, dates use exact ISO strings and totals use exact numeric equality. Each field has 20 opportunities. The 26 manually checked amounts come from three bills and require the correct page and multiplicity, without testing description alignment.

| Measure | Tesseract | Apple Vision | Sarvam | Gemini |
|---|---:|---:|---:|---:|
| patient_name | 19 | 20 | 20 | 20 |
| admission_date | 20 | 20 | 20 | 20 |
| discharge_date | 19 | 19 | 19 | 19 |
| diagnosis | 20 | 20 | 20 | 19 |
| total_billed | 19 | 19 | 16 | 19 |
| all field values | 97 | 98 | 95 | 97 |
| sample line amounts | 25 | 26 | 26 | 26 |
| Seconds per claim (median / p95) | 2.19 / 2.58 | 1.37 / 1.52 | 8.06 / 9.64 | 5.17 / 6.53 |

Gemini matched all five fields on 18/20 claims. 100/100 source indices were in range.

102,748 input tokens and 9,444 output tokens. Estimated standard cost $0.0399 total, $0.00199 per claim.

- CLM008 — total_billed

- CLM016 — discharge_date, diagnosis

## Review of all three mismatches

- CLM008, scan 04 — the original bill visibly prints ₹97,250. Gemini preserved it. Extracted lines add to ₹57,250, matching gold. This was the only claim with a difference between extracted charges and printed total. Route the difference to review.
- CLM016, scans 01 and 02 — both show admission on 16 October and discharge on 14 October 2026. Gemini preserved the impossible chronology. Gold specifies 17 October. Flag it and retain both source pages.
- CLM016 — Gemini returned “Catarat” for “Cataract”. Validate potential procedure matches before applying a waiting period or sub-limit.

All discrepancies count against the raw score. In-range source indices do not establish citation accuracy. No handwriting-specific or held-out accuracy was measured.

## Measurement limits

The same PNG rendering and page order were used across engines. Gemini received one request per packet without gold labels. Times exclude rendering. OCR times sum page durations including polling where applicable, so they do not measure parallel wall time. Gemini times measure successful requests. Token estimates use [Google standard pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite) at USD 0.25 per million input and 1.50 per million output tokens. Actual billing and free credits were not checked.

See the [README](../README.md) to score Gemini. The OCR columns are historical results. Compare end-to-end field selections on held-out packets before making a production provider decision.
