# Archived OCR benchmark — local engines and Sarvam Document AI Parse

## Measured results

20 labelled claims, 46 scanned PDF pages rendered at 180 dpi and 46 native-resolution JPEGs. Each engine processed the same 92 pages. Each field has 20 opportunities. The manually transcribed sample contains 26 line amounts from three printed bills.

| Measure | tesseract | vision | sarvam |
|---|---:|---:|---:|
| pages | 92 | 92 | 92 |
| empty or failed pages | 0 | 0 | 0 |
| patient_name | 19 | 20 | 20 |
| admission_date | 20 | 20 | 20 |
| discharge_date | 19 | 19 | 19 |
| diagnosis | 20 | 20 | 20 |
| total_billed | 19 | 19 | 16 |
| all field values | 97 | 98 | 95 |
| sample line amounts | 25 | 26 | 26 |
| median seconds/page | 0.406 | 0.29 | 1.461 |
| p95 seconds/page | 0.789 | 0.344 | 2.53 |

## Hosted run

[Parse API](https://docs.sarvam.ai/api/api-guides-tutorials/document-intelligence/how-to/parse) with en-IN, Markdown output and text blocks from the results endpoint. One PNG per job with up to four concurrent requests. The service did not identify an exact model revision. Hosted timings include upload, queueing, polling and retrieval, excluding rendering. Local timings are from the earlier run. Compare observed turnaround, not isolated model speed.

At the [standard rate](https://docs.sarvam.ai/api/getting-started/pricing) of ₹0.50/page, 92 pages cost an estimated ₹46 or ₹2.30 per claim before discounts or credits. Account charges were not verified.

For CLM001, CLM007, CLM008 and CLM015 the Sarvam result blocks included TOTAL without its amount. Tesseract and Apple Vision recovered the gold value in three of those cases. On CLM008 retain the conflicting printed total for investigation. Do not infer the printed total from the line sum. Sarvam and Apple Vision recovered all sampled line amounts, which does not establish row alignment.

Across these 100 targets, the union of Tesseract and Sarvam covers 98. This is an upper bound for selecting between their observed values using the gold labels. Test a real fallback trigger independently before deployment.

## How to interpret these results

Coverage means the expected value appeared somewhere on a page of the right claim. It cannot tell whether a date was assigned to the correct field or a price to the correct line. No precision, extraction F1, handwriting or Hindi accuracy is implied. Matching ignores case and word separators, requires ISO dates and matches whole rupee amounts printed with .00. Spaces after thousands separators were normalized after inspecting the initial run. The three bill checks count repeated amounts separately. This is a development sample, not a held-out test.

- CLM008 — both local engines read ₹97,250 against gold ₹57,250. The gold reason flags a mismatch. Preserve the printed total, summed lines and discrepancy separately for review.
- CLM016 — none of the three engines found the expected discharge date. The gold reason reports an impossible chronology. Preserve source dates instead of silently correcting them.
- CLM001 — Tesseract rendered the pharmacy amount as “5,300, 00”. A permissive decimal conversion could mask an error. Flag ambiguous amounts for verification.

Local timing includes one local process launch per page and excludes image preparation. The two runs overlapped on this Mac. Repeat in the deployment environment before sizing workers. Local API charges were ₹0. Hardware and energy costs were not measured.
