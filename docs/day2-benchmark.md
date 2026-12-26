# Day 2 claims benchmark

## Extraction

Gemini 3.1 Flash-Lite, extraction version `pages-v3`. Gold labels stayed
outside the worker. The 20 labeled claims are development examples used in
earlier benchmarks. These scores do not estimate hidden-set performance.

| Gold field | Matched | F1 |
|---|---:|---:|
| Patient name | 20/20 | 100% |
| Admission date | 20/20 | 100% |
| Discharge date | 19/20 | 95% |
| Diagnosis | 18/20 | 90% |
| Total billed | 19/20 | 95% |

Macro F1 was 96%. All five fields matched on 16 of 20 claims. All 26 line
amounts matched on the three manually transcribed sample bills, compared
as multisets per source page. This sample does not validate line descriptions,
categories or extraction on every bill.

| Claim | Strict mismatch | Review finding |
|---|---|---|
| CLM008 | Total billed | Page 4 prints ₹97,250. The lines sum to ₹57,250, matching gold. The ₹40,000 discrepancy triggered total_mismatch. |
| CLM012 | Diagnosis | Page 3 returned Cataract (H25.9). Gold contains only Cataract. |
| CLM016 | Discharge date | Pages 1 and 2 show discharge on 14 October before admission on 16 October 2026. Gold uses 17 October. Both pages triggered impossible_dates. |
| CLM018 | Diagnosis | Page 4 returned Catarat instead of Cataract. |

See the [prior source review](gemini-benchmark.md) for CLM008 and CLM016.
Preserve the printed values in evidence. Store normalized diagnoses separately
and route conflicting evidence to officers before adjudication.

## Fraud and quality checks

All 60 claims reached ready. Of 286 pages, 274 went to Gemini after removing
12 repeated pages within packets. Twelve claims triggered at least one signal.
The broader reconciliation review queue contained 19 claims, including missing
or uncertain evidence and other conflicts.

| Signal | Claims | Evidence |
|---|---:|---|
| Duplicate bill | 2 | CLM021 p1 matched CLM056 p3. CLM032 p2 matched CLM004 p1. Hospital, bill ID, discharge date and amount agreed. Neither match required identical pixels. |
| Impossible dates | 1 | CLM016 p1 and p2 |
| Total mismatch | 2 | CLM008 differed by ₹40,000 and CLM041 by ₹22,000. |
| Name or age mismatch | 7 | CLM023 and CLM049 had different names and a 14-year difference between bill and discharge. CLM002, CLM031, CLM047, CLM053 and CLM059 had consistent reported ages one year from policy-derived age. |

Both anomalies explicitly described in gold reasons were detected. Full flag
precision and recall are unknown. The remaining cases lack independent
per-flag labels. A matching pair can be flagged in either order depending on
which claim finishes first. Prioritize reviewing the five one-year differences
before changing age thresholds. Keep the underlying age evidence available.

## Performance and cost

The local run started with one worker and increased to three. PostgreSQL
recorded 76 attempts for 60 distinct ready jobs. Ten claims needed retries.
End-to-end measurements include retries, upload, queue time and polling.
CLM029 used the original runner's logged 12.61 seconds because a second
poller recorded only the end of the same job. No second job was created.

| Stage | Samples | Median | p95 |
|---|---:|---:|---:|
| Upload to ready | 60 | 10.88 s | 114.04 s |
| SOAP lookup | 50 | 4.82 s | 10.08 s |
| Deduplication and Gemini extraction | 50 | 7.74 s | 12.95 s |
| Reconciliation | 50 | 1.67 ms | 5.27 ms |
| Bill matching | 50 | 118 ms | 316 ms |

Stage metrics cover single-attempt claims to avoid counting checkpoint
reads as provider calls. SOAP and extraction run concurrently. The slowest
claim, CLM045, took 200.01 seconds. Investigate extraction timeouts before
projecting throughput to production.

The 60 saved responses recorded 311,508 input and 71,767 output tokens.
At [Google standard prices](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)
of $0.25 and $1.50 per million respectively, the estimate is $0.1855
or ₹16.70 total at an illustrative ₹90/USD, averaging ₹0.28 per claim.
Failed requests may incur unrecorded charges. This estimate excludes
infrastructure, taxes and credits. Actual invoices were not checked.

See the [run instructions](../README.md#day-2-full-synthetic-benchmark).

## Reconciliation replay

Replaying the same 60 packets reduced identity alerts from seven to two
(CLM023 and CLM049) and review requests from 19 to 15. The remaining five
age differences had at least two distinct document types agreeing with
the SOAP age within one year of the calculated admission age. The worker
keeps the latter as the selected value and records `within_tolerance`
on the corroborating evidence. Other conflicts still trigger review.

The selected diagnosis lives in `result.reconciliation.fields.diagnosis.value`.
The original text, page and trailing code remain available as `raw_value`,
`page` and `code`. Only explicit spelling aliases are corrected. Codes
are parsed syntactically and are not clinically validated. Different codes
on separate pages still trigger review. Raw extraction remains unchanged.

On the same 20 development claims, normalized diagnosis matches increased
from 18 to 20. Macro F1 increased from 96% to 98%, with 18 complete matches.
CLM008 and CLM016 retained their discrepancies. This is an in-sample replay
using previously recorded cross-claim matches.

Run from the repository root with the updated worker image and saved batch.

```sh
docker compose run --rm --no-deps -T -v "$PWD/data/evaluations/day2:/batch:ro" worker python - < evaluations/replay_reconciliation.py > data/evaluations/reconciled.json
.venv/bin/python - <<'PY'
import json
from pathlib import Path
from zipfile import ZipFile
from evaluations.dataset import PACK
from evaluations.metrics import evaluate

rows = json.loads(Path("data/evaluations/reconciled.json").read_text())
with ZipFile(PACK) as archive:
    scores = evaluate(json.loads(archive.read("gold_set_20.json")), rows)
print(scores["macro_f1"], scores["complete_matches"])
print("Review", sum(row["review"] for row in rows.values()))
print("Identity alerts", [k for k,v in rows.items() if "name_age_mismatch" in v["fraud_flags"]])
PY
```

### Day 5 extraction safeguards

Blank text observations count as missing. A discharge summary has priority
for stay dates, followed by the hospital bill, then other observations in
page order. A lab or prescription page cannot supply the hospital invoice
number or total. Its observations remain available as context.

A malformed structured response, missing page, or invalid charge reference
gets one correction request within the worker deadline. The second request
uses the same images and a fixed format reminder. Token counters include
both responses on successful recovery. Valid conflicting evidence does not
trigger another model call. Only local image matching can mark duplicates.

The 10-page and 40-page tests render synthetic PDFs, deduplicate the images
and simulate an incomplete Gemini response followed by a complete response.
They exercise page handling and recovery. Live OCR quality for large scans
remains unverified. Packets above the 12 MiB rendered limit are rejected.
