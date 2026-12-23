# StarrHealth dataset profile

The index matches all 286 claim documents across 60 claims. Claim IDs are unique within each input and all gold IDs appear in the index.

| Measurement | Result |
|---|---|
| Files per claim × number of claims | 4 × 18, 5 × 38, 6 × 4 |
| Claim files | 144 PDFs, 142 JPEGs, 0 PNGs |
| Total claim pages including photos | 286 |
| PDF pages with extractable text | 0 of 144 |
| Repeated files by SHA-256 | 0 |
| Repeated RGB pages at matching dimensions | 12 |
| Additional occurrences within the same claim | 12 |
| First occurrences in another claim | 0 |
| Claims with network flag in index | 0 |
| Gold labels | 20 of 60 |
| Decisions × count | approve × 6, partial × 12, query × 2 |
| Rejected claims | 0 |
| Approvals below billed amount | 6 of 6 |
| Queries with positive payable | 2 |

## Policy text availability

- family_policy_wording.pdf — 1/1 pages contain text
- senior_policy_wording.pdf — 1/1 pages contain text
- smart_policy_wording.pdf — 1/1 pages contain text

## Interpretation

The checks count occurrences after the first match. PDFs are rendered at 96 dpi and photos decoded at native resolution. Exact equality misses resized, recompressed and rephotographed bills. A matching page alone cannot establish fraud.

Text presence does not measure OCR accuracy. Benchmark image extraction separately from policy parsing. Treat absent network status as unknown. Keep decision classification separate from payable arithmetic and add synthetic rejection tests.
