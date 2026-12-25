# Changelog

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
