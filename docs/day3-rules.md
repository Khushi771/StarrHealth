# Inpatient adjudication v1

The [plan table](../backend/app/core/policy_rules.py) pins the synthetic PDF
hashes. All clauses are on page 1. The [engine](../backend/app/services/rules/engine.py)
uses the plan returned by SOAP, normalized diagnosis and extracted bill lines.
All amounts are provisional. No call to Gemini or SOAP is needed for calculation.

| Plan | Normal / ICU daily limit | Cataract per eye | Co-pay |
|---|---|---|---|
| FAMILY | ₹6,000 / ₹12,000 | ₹35,000 | None |
| SENIOR | ₹5,000 / ₹10,000 | ₹30,000 | 20% |
| SMART | 1% / 2% of sum insured | ₹40,000 | 10% from age 61 at admission |

Eligibility checks cover duration, day care, the 30-day illness wait with
accident exception, two calendar years for specified conditions and exclusions.
Clause 5.1 exclusions precede room proration. Only room rent, nursing, doctor,
surgeon, anaesthetist and OT lines receive the room factor. The cataract
ceiling precedes both final deductions. Before 1 January 2027, co-pay comes
before the annual balance cap. From that admission date onward, apply the
annual cap first and combined co-pay last. Each stage uses Decimal,
half-up paise and largest-remainder allocation with ties in bill order.

For each line, billed minus excluded, prorated, sub_limit, copay and
annual_limit equals payable. The worker returns clause reasons and page numbers.
A Family claim with ₹16,000 rent for two days at ₹8,000, ₹4,000 nursing and
₹2,000 medicines yields ₹12,000 + ₹3,000 + ₹2,000 = ₹17,000.

## Evidence limits

The [Evidence model](../backend/app/services/rules/eligibility.py) accepts
verified dates, accident status, treatment exclusions, day-care status,
hours, continuity, eye count and remaining cover. New uploads extract documented
onset, accident status, stay times or duration, continuity, eyes operated
and treatment exclusion indicators. The remaining balance and confirmation
of a listed day-care exception are separate inputs. M7 classifies day care
from dates and discharge evidence for admissions from January 2027. The baseline records assumptions
about onset, overnight duration, continuity, one eye and available annual
balance when applicable. Confirm these before settlement. The initial
waiting window without sufficient evidence triggers a query. Mixed room
segments or missing rates trigger review with unprorated estimates. Unknown
plans return a query without an amount. A fraud signal requires investigation.
The original wording does not include the day-care annexure.

## Offline replay

Run from the root after the Day 2 batch with the current worker image.

```sh
docker compose build worker
docker compose run --rm --no-deps -T -v "$PWD/data/evaluations/day2:/batch:ro" worker python - < evaluations/replay_rules.py > data/evaluations/rules.json
.venv/bin/python -m evaluations.score_rules
```

All 60 line totals reconciled. The replay produced 44 partial, 8 query and
8 reject recommendations. Only 20 have gold labels. Of those, 14 amounts
matched exactly, mean absolute error was ₹0.107 and maximum error was ₹0.56.
The six non-exact amounts involved proration. Gold amounts are whole rupees
and the exact rounding convention is unconfirmed.

All 12 partial and both query labels matched. Six gold approvals pay less
than billed, so the written full-payment rule classified all six as partial.
For example CLM001 pays ₹51,300 against ₹51,950 billed. Overall agreement
was 14/20. No gold rejections are available. Preserve this discrepancy until
the organizer specifies how reduced payments should be classified.

### Day 5 rounding investigation

Run `python -m evaluations.score_rules` after the replay above. The
`rounding_exact_matches` report isolates the six labelled claims with room
proration and no subsequent sub-limit, annual cap or co-pay deduction.
This avoids confusing the allocation of a later cap with room proration.

| Calculation | Exact matches in that group |
|---|---|
| Current paise allocation | 0/6 |
| Round the final total to whole rupees | 4/6 |
| Round each prorated line to whole rupees before summing | 6/6 |

For CLM010 and CLM015, the two affected fractional charges round to ₹1,778
and ₹2,667. Rounding the combined amount gives ₹4,444 instead of ₹4,445.
Line rounding is a hypothesis based on six examples. Confirm settlement
precision with Starr before changing the rules or any historical decisions.
