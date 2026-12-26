# Changelog

## 2026-12-26 — M7 adjudication corrections

- Apply combined co-pay last for admissions from 1 January 2027 so the officer
  sees the correct payment when annual cover is limited. Show the same order
  in claim and line breakdowns. Earlier admissions keep the original rules.
- Apply cataract waiting periods and limits to phacoemulsification. Recognize
  day-care labels in discharge diagnoses and with Unicode hyphens. Route
  conflicting stays of 24 hours or more to review.
- Replayed 60 saved claims with identical results. Added tests for the date
  and duration boundaries, exhausted cover and multi-line paise allocation.

## 2026-12-25 — M7 · Starr Health 2027 endorsement

Starr Health approved day-care coverage and additional non-network cost
sharing for the new policy year. Admissions from 1 January 2027 use
`starr-2027-01`. Earlier admissions keep `inpatient-v1`.

- Classify day care from discharge evidence or equal admission and discharge
  dates. Skip room limits and proportional reductions. Continue all other
  applicable checks, including waiting periods and cataract limits.
- Add 15 percentage points for non-network care after deductions, with a
  combined 30% ceiling. Let an officer resolve unknown status and retain
  the prior recommendation.
- Expose claim type in the decision reason, claims API and opt-in
  evaluation API. Add eight before/after scenarios and queue recovery tests.
