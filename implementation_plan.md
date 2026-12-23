# Starr Health Claims Copilot
## Implementation plan • 23 December 2026 • Day 1 • Extraction decision

**Objective.** Help five claims officers review hospital claims faster while retaining authority over every submission. At 40,000 claims per month and 10–40 pages per claim, the workload is roughly 400,000–1.6 million pages per month. The current four-day turnaround includes time spent waiting. Measure queue time separately from active review time.

**Delivery commitment.** Build one complete path from intake to a reconciled decision. The officer must be able to select a deduction, inspect the source bill and policy wording, reproduce the calculation and correct it with an audited reason. Section 3 reports the measured extraction benchmark. Pilot and end-to-end evaluation targets remain unverified.

| Priority | Five-day deliverable | Acceptance evidence |
|---|---|---|
| M1 | Pilot, risks, architecture and India deployment boundary | Rollout gates and data flow below |
| M2 | Multi-file intake, durable processing, direct image extraction and validation | Restart a worker mid-claim and recover without duplicate lines |
| M3 | Versioned arithmetic and cited clause interpretation | Reproduce each rupee from source observations and rule trace |
| M4 | Four fraud and quality signals | Positive and negative fixtures with linked evidence |
| M5 | Queue, evidence viewer, approval, override and timing | Replay a corrected claim from audit history |
| M6 | Policy lookup, submission and reconciliation | Demonstrate expiry and recovery after a lost response |
| M7 | Portal change, changelog and regression comparison | Versioned change with before/after results once released |
| G1–G2 | Evaluation runner and automated/human audit trail | Export per-claim errors, costs, latency and event history |
| Bonus | Docker Compose first, Hindi handwriting second | Clean install and labelled Hindi examples. Claim chat only after mandatory checks pass |

## 1. Architecture and ownership

```mermaid
flowchart TD
  A[Officer upload or flagged eval API] --> B[FastAPI and PostgreSQL job table]
  B --> C[Python worker]
  C --> D[Secure fetch and render]
  C --> E[SOAP GetPolicy]
  D --> F[Gemini 3.1 Flash-Lite structured extraction]
  F --> V{Schema and evidence checks pass?}
  V -->|Yes| G[Reconcile observations]
  V -->|No| T[Flag conflicting evidence for officer review]
  T --> G
  E --> G
  G --> H[Fraud checks]
  G --> I[Decimal rules]
  J[Versioned policy PDFs] --> K[Clause registry and retrieval]
  K --> L[LLM interpretation and evidence validation]
  G --> L
  L --> I
  J --> M[Reviewed rule configuration]
  M --> I
  I --> N[Decision orchestrator]
  H --> N
  N --> O[Officer review]
  N --> P[Evaluation result]
  O --> Q[Transactional outbox]
  Q --> R[SOAP submit and reconcile]
  B --> S[Audit events]
  N --> S
  O --> S
  R --> S
```

Use Python 3.12, FastAPI, Pydantic v2, direct asyncpg queries. Run the worker as a separate process sharing PostgreSQL 16 with pgvector. Store originals and rendered pages in restricted India-hosted storage. Use React, TypeScript and Vite for the workbench, PyMuPDF and Pillow for rendering, OpenCV for difficult scans, and httpx with hardened lxml parsing for SOAP.

Start with one database and a durable jobs table. Add a broker or approximate vector index only if measured contention or retrieval latency warrants it. Defer graph analytics, a full rules editor and dedicated administration screens.

### Durable state

| Records | What must survive a restart |
|---|---|
| claims, jobs | External ID, input fingerprint, source, network flag, stage, attempts, next retry, lease expiry, version and timestamps |
| documents, pages, observations | Hash, storage key, page class, raw and normalized values, source page, bounding box if available, confidence and extractor version |
| resolved_fields, line_items, fraud_signals | Chosen observation, alternatives, conflicts, evidence and match references |
| policy_versions, clauses, rule_versions | PDF hash, plan, effective dates, section, page, exact text, embedding and reviewed parameters |
| decisions, adjustments | Immutable recommendation and officer revisions, ordered deductions, amounts, clause IDs and reasons |
| outbox, audit_events, eval_runs | Request ID, attempts, reconciliation, actor, correlation ID, timing, cost and benchmark configuration |

Lease eligible jobs with PostgreSQL row locking and SKIP LOCKED. Commit the lease before network calls. Heartbeat long jobs, recover expired leases and reject writes from stale workers. Make each stage repeatable with unique claim, input version and stage keys. Commit outputs, progress and the next job atomically. Retry transient failures with jitter and bounded backoff. Retain failed jobs for diagnosis and explicit replay.

## 2. Intake and evaluation contract

Officer uploads accept multiple PDFs, JPEGs and PNGs with policy number and network status. Both entry points use the same worker. Set `ENABLE_EVAL_HOOK=true` on the evaluation deployment. Otherwise return 404 for evaluation routes. Keep evaluation data and submissions separate from officer cases while preserving cross-claim comparisons within each evaluation run.

**POST /api/eval/claims**

```json
{"claim_id":"EXAMPLE","policy_number":"EXAMPLE-POLICY","files":["https://example.org/bill.pdf"],"network":true}
```

Persist the request and download job before returning HTTP 202. The worker downloads the files asynchronously. Identical retries return the existing URL. Reject a conflicting payload for the same ID within a run.

```json
{"status_url":"/api/eval/claims/EXAMPLE"}
```

**GET the returned status URL.** Use only queued, processing, ready or failed. Return a null result until ready. Example ready response with illustrative data follows.

```json
{
  "status":"ready",
  "result":{
    "decision":"partial",
    "payable_amount":24000,
    "fields":{
      "patient_name":"Example Member",
      "admission_date":"2026-11-01",
      "discharge_date":"2026-11-03",
      "diagnosis":"Cataract",
      "total_billed":84500
    },
    "fraud_flags":[]
  }
}
```

Use numeric rupees and ISO dates. Keep progress, reasons and debug detail in the officer API. Preserve network status for rule evaluation. The supplied index lacks network values. Record any benchmark fixture assumption and run both values for affected rules.

Limit bytes, pages, redirects, duration and concurrency. Validate actual file types. Allow only HTTP(S) through a controlled downloader that checks resolved destinations on every connection and redirect, blocks private, loopback, link-local and metadata targets, and enforces egress restrictions. Redact signed URLs. Treat all document text as untrusted evidence.

## 3. Extraction and reconciliation

1. Hash originals, render pages, retain page order and transformation coordinates. Correct rotation and skew. Detect repeated pages before summing lines. Preserve links to every occurrence.
2. Run SOAP policy lookup in parallel with direct image extraction. Classify each page as bill, discharge, prescription, ID or other. Keep lab reports under other with a subtype.
3. Extract name, age, DOB, dates, diagnosis, hospital, bill number, total, room type, daily rate, days, procedure and eye where applicable. For each charge capture description, quantity, rate, amount and category. Distinguish subtotals, deposits, discounts and final bill rows from payable lines.
4. Validate typed output. Preserve original Hindi text alongside any English gloss. Record page, evidence snippet and optional verified coordinates for every observation. If coordinates are unreliable, open the source page without a fabricated highlight.
5. Resolve fields using source authority. Use the final bill for billed amounts, discharge summary for clinical facts and policy lookup for membership. Retain competing values. Normalize punctuation, spelling and dates before comparison. Never silently fill a missing fact from a guess.

### Model selection and validation

**Use Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`) for direct image-to-JSON extraction in the synthetic prototype.**

Send ordered page images with a versioned prompt and response schema. Keep `GEMINI_KEY` server-side. The benchmark used one request per claim (4–6 pages). Test 10–40 page packets before relying on that strategy at deployment scale. If splitting a claim, preserve original page IDs and reconcile results across batches.

| Measured on 20 labelled claims, 92 pages | Flash-Lite result |
|---|---|
| Selected fields matching gold | 97 of 100 across five fields |
| Claims matching all five fields | 18 of 20 |
| Sample line amounts | 26 of 26 across three bills |
| Median and p95 request time | 5.17 s and 6.53 s per claim |
| Estimated standard API cost | USD 0.0399 for the run, about USD 0.002 per claim |

The OCR baselines measured whether a value appeared anywhere in a packet. Flash-Lite selected a single value and returned source-page references. All 100 field references were in range. Evidence correctness, line-to-description alignment, page classification and Hindi handwriting still need separate tests. Reproduce the comparison offline with `python -m evaluations.gemini_score` using the existing caches.

**Verification path.** Validate the schema, dates, source indices and amounts in Python. Retry malformed output once with validation feedback. Route unresolved material conflicts to an officer. Use only synthetic documents with hosted providers until the India deployment checks in section 8 pass.

**Regression cases.** Preserve CLM008’s printed ₹97,250 separately from its ₹57,250 line sum. Flag CLM016’s discharge before admission and retain the printed dates. Its diagnosis was extracted as “Catarat”. Check possible matches against the clinical source before applying cataract rules. Never silently correct evidence to match gold.

### Quality signals

| API flag | Evidence and counterexample |
|---|---|
| duplicate_bill | Compare bill hashes across distinct claims. Use perceptual similarity and normalized hospital, bill ID, date and amount for candidate matches. A shared diagnosis or repeated page in one packet is insufficient. |
| impossible_dates | Compare admission and discharge after parsing ambiguous dates. Same-day care alone is valid evidence for review under clause 1.1. |
| total_mismatch | Compare reconstructed final lines against the stated total after explicit adjustments. Preserve both totals and the difference. Avoid double-counting summaries. |
| name_age_mismatch | Compare member and patient observations across pages, allowing transliteration, initials and birthdays. Preserve conflicting sources for officer review. |

Index bill fingerprints transactionally before marking a claim ready. Test ordered submissions, concurrent arrivals and replay. Flag material inconsistencies for investigation under 7.4. A signal alone does not establish fraud.

## 4. Adjudication and evidence

The following baseline comes from all three supplied PDFs, sections 4 and 6. Select by GetPolicy plan and pinned wording version. SI means sum insured.

| Plan | Normal room per day | ICU per day | Cataract per eye | Co-pay after deductions and limits |
|---|---:|---:|---:|---|
| Starr Family Floater | ₹6,000 | ₹12,000 | ₹35,000 | None |
| Starr Senior Care | ₹5,000 | ₹10,000 | ₹30,000 | 20% on every admissible claim |
| Starr Smart Health | 1% of SI | 2% of SI | ₹40,000 | 10% at age 61 or older on admission, otherwise zero |

### Calculation sequence

1. **Eligibility, clauses 1.1, 2.1, 3.1–3.2 and 5.2.** Check 24-hour hospitalization or documented day-care exception. The initial 30-day illness wait excludes accidents. Cataract, inguinal hernia, knee replacement, hysterectomy and kidney stones require 24 months of continuous coverage. Use calendar anniversaries. Check cosmetic treatment, self-inflicted injury and treatment outside India. Missing onset, continuity or day-care evidence must be explicit. Obtain clarification where the supplied records cannot establish eligibility.
2. **Line exclusions, 5.1.** Exclude admission kits, toiletries, attendant charges, documentation charges, gloves, attendant diet, telephone and cosmetic charges. Distinguish attendant diet from patient diet. Apply each exclusion once.
3. **Room limits, 4.1–4.2.** Cap actual daily rent at the applicable limit. For each attributable stay segment multiply nursing, doctor visits, surgeon, anaesthetist and OT charges by min(1, limit / actual daily rent). Pharmacy, implants, consumables and diagnostics remain outside proration. Handle zero or missing rates and mixed ICU stays without guessing allocations.
4. **Sub-limit, 4.3.** Apply the per-eye cataract ceiling to the remaining eligible amount. Preserve evidence for laterality.
5. **Cost sharing, 6.1.** Calculate age on admission from DOB. Apply co-pay after other deductions and sub-limits. Enforce the annual coverage ceiling under 1.3. GetPolicy provides SI but no consumed balance. Label any assumption of full availability and require balance confirmation before live settlement.
6. **Reconcile totals.** Use Decimal throughout. Proposed convention pending confirmation is paise precision with half-up final rounding. Allocate shared deductions proportionally across eligible lines with deterministic residual-paise distribution. Assert nonnegative lines and exact agreement between the sum of final lines and payable. Record billed, excluded, prorated, capped, co-pay and final values with reasons even for unchanged lines.

**Worked checks.** A Family Floater normal room at ₹8,000/day for two days allows ₹12,000 of ₹16,000. Nursing of ₹4,000 becomes ₹3,000. Pharmacy of ₹2,000 stays ₹2,000. With no other deductions the total is ₹17,000. For Senior Care cataract with ₹50,000 eligible, clause 4.3 caps at ₹30,000 and 6.1 deducts ₹6,000, leaving ₹24,000.

### Clause interpretation

Maintain reviewed machine-readable rules alongside a registry keyed by plan, wording hash, clause and PDF page. Retrieve known clauses directly. For ambiguous clinical descriptions, filter by plan and version before lexical search and exact pgvector similarity. Evaluate Flash-Lite separately for clause reasoning before relying on it. Ask the model for interpretation, supporting quote, clause ID, linked observation IDs and uncertainty. Verify the quote against the stored page and check applicability. Reject unsupported evidence and route unresolved material ambiguity to an officer. The model cannot calculate money, author rules, submit decisions or select the final outcome.

### Decision policy and unresolved contract

Compute the supportable amount independently of the decision. Material conflict or insufficient evidence produces **query** with a provisional amount where possible. A confirmed exclusion or zero entitlement produces **reject**. Under the written brief full payment means **approve** and a positive reduced amount means **partial**.

**Organizer clarification required.** All six gold approvals pay less than billed. CLM001 pays ₹51,300 against ₹51,950. CLM002 is partial at ₹29,900 against ₹32,900. Both cite 5.1. No documented threshold explains the distinction. Keep the written rule as the provisional baseline, isolate decision mapping in a versioned function and report discrepancies separately. Never use claim IDs or fit an arbitrary threshold. CLM008 and CLM016 are queries with ₹43,743 and ₹40,000 respectively. Preserve their provisional amounts in regression checks.

## 5. Officer workbench and audit

Use a light clinical interface, navy-teal actions, tabular currency, keyboard navigation and text labels alongside status colors. Show queue age, processing stage, failures, flags and review status. Search by claim ID and filter by owner and status. Poll active jobs every two seconds, backing off when idle.

The left pane shows the original page with zoom, rotation and available highlights. The right pane shows resolved fields, competing sources, itemized calculations, fraud evidence and citations. Selecting a field opens its page. Selecting a deduction opens both the bill line and policy clause. Display provisional and approved amounts distinctly.

An officer can accept the recommendation, request evidence or override the amount or decision. Require a reason for any override. Recalculate dependent values after field corrections. Use optimistic concurrency to prevent two officers overwriting each other. Save the original recommendation, new revision and audit event in one transaction. Only explicitly authorized final decisions enter the submission outbox.

Record event ID, actor or service, UTC time, correlation ID, reason, before/after references, evidence hashes, prompt/model versions and rule version for extraction, calculations, flags, review, replay and synchronization. Deny application updates and deletes on audit rows. Restrict access to sensitive evidence and exclude credentials and raw tokens. Track queue wait, processing time, active review, total turnaround and override rate.

## 6. SOAP adapter

[Sandbox contract](https://d1zpa9eaxy19y4.cloudfront.net/) specifies SOAP 1.1 POST to `/core`, SOAPAction and namespace `http://starrhealth.example/core/v1`. Escape generated XML and disable external entities and DTDs. Expect 2–6 seconds per call. Start with a 12-second read timeout and tune from traces.

| Operation | Handling |
|---|---|
| Login | Cache token in memory. Renew before five minutes or 25 calls. Serialize refresh to avoid concurrent logins. |
| GetPolicy | Fetch plan, member identity, age, gender, DOB, sum insured and first policy start date. Pin the response used for calculation. |
| SubmitClaimDecision | Persist one RequestId per claim and authorized decision revision before sending. Send ClaimId, uppercase Decision, PayableAmount, Remarks and RequestId with SessionToken. Store reference and status. |
| GetClaimStatus | Compare status, reference and amount against the outbox. Escalate conflicts and keep them visible until resolved. |

On SESSION_EXPIRED refresh and replay once. On SYSTEM_BUSY retry with bounded exponential backoff and jitter. Route POLICY_NOT_FOUND to review. Stop on INVALID_REQUEST and surface the mapping error. After an uncertain submission, check status first, then reuse the same RequestId if a retry is necessary. Never generate a fresh ID merely because a response was lost. Require explicit reconciliation before amending an already submitted revision. Evaluation requests never auto-submit.

## 7. Evaluation, change control and delivery

Use the [synthetic pack](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832538736-starr_claims_v1.zip) privately. Its 60 claims contain 286 PDF/JPG files. The 20 labelled cases comprise 6 approvals, 12 partials, 2 queries and no rejects. Keep gold labels available only to the scoring process. Use the other 40 for robustness checks without claiming labelled accuracy.

**Planned runner** — `python -m evaluations.run --dataset gold_set_20.json --rules-version v1`. Run in a clean namespace, submit claims sequentially through the public contract, poll to completion and save anonymized per-case errors plus a run manifest. Pin input hashes, commit, policy/rules versions, model settings, normalization, prices and run time. Compare cached extraction replays with live end-to-end runs separately.

| Measure | Definition and proposed goal |
|---|---|
| Field F1 | Normalize names, dates, diagnoses and amounts using published rules. A wrong value gives one false positive and one false negative. Report per-field and macro F1, target ≥95%. |
| Payable | Report exact matches, mean absolute rupee error and worst errors, including queries. Target ≥17/20 exact and MAE below ₹500. |
| Decisions | Report confusion matrix, failures and exact accuracy over all 20. Target ≥18/20 subject to label clarification. |
| Evidence and fraud | Verify every displayed quote and measure clause relevance separately. Report per-flag precision and recall on independently annotated positives and negatives. |
| Operations | Capture p50/p95 queue, OCR, extraction, SOAP, rules and total latency. Sum OCR pages, token usage and retries at recorded rates for ₹ per claim. Mark missing costs unknown. |

Separate extraction, reconciliation, rule, decision and citation errors. Report failed claims and coverage alongside numeric metrics. Test 30-day and 24-month boundaries, accident exception, age 60/61, ICU transitions, rejection, duplicate replay, total mismatch, invalid dates, stale leases, provider outage, expired sessions and lost submission responses. Add contract tests for flag-off behavior and exact response keys.

### M7 release protocol

The portal change scheduled for 23 December at 10:00 AM is absent from the supplied materials. Obtain the exact new type, co-pay conditions, precedence, effective date and examples before defining v2. Capture the request in a dated issue. Freeze v1 outputs and implement the new type across intake, validation, display and rules. Preserve the external test contract. Clarify how the new type is identified if no existing input establishes it.

Add matching, nonmatching, boundary and overlapping-rule fixtures. Replay identical observations under both versions and then run live regression. Publish changed cases, reasons, accuracy and payable deltas in CHANGELOG.md with commit and rollback instructions. Pin in-flight jobs to their starting version. Roll back by switching the active version for new jobs while retaining historical decisions.

### Five-day sequence

| Day | Exit criterion |
|---|---|
| 1 | Completed the extraction benchmark and live sandbox policy lookup. Next, build the end-to-end scorer and process one case through the API. |
| 2 | Process all 60 packets, inspect failures and demonstrate durable recovery and cross-document evidence. |
| 3 | Complete rules, citations and fraud checks. Review the 20-case error report. |
| 4 | Complete officer corrections, audit and SOAP reconciliation. Test the Compose installation on a clean environment. |
| 5 | Freeze changes, repeat evals, verify deployment and rehearse the walkthrough. |

Start M7 when the portal releases it. Defer optional chat, advanced search indexes and elaborate dashboards before compromising core tests.

## 8. Deployment and five-officer pilot

**Discovery.** Shadow five officers across plan types. Ask where delays occur, how they verify mismatches, who authorizes overrides and which records establish remaining SI. Measure baseline median and p95 time by stage, rework, error severity and volume. Confirm the meaning of the reported four-day baseline before comparing it with pilot results.

**Deployment.** Provide web, API, worker and PostgreSQL/pgvector services with persistent volumes, health checks and a documented restore test. A clean machine should start the configured stack with `docker compose up --build`. Supply placeholder-only environment settings for database, approved providers, SOAP endpoint and credentials, storage and evaluation flag. Exclude secrets, claims, gold labels, database dumps and raw traces from public Git. Verify the public repository and share the tested commit, setup guide and sanitized eval report.

**India boundary.** Restrict originals, derived text, embeddings, inference, logs, backups and disaster recovery to approved India locations. Verify provider processing, retention, subcontractors and failover before transmitting any claim. If unverified, use approved local inference or hold for manual review. Restrict the supplied sandbox to synthetic testing. Require an approved core endpoint for real data. Enforce authenticated officer roles, least privilege, encrypted transport and storage, access logging, approved retention and deletion, and outbound allowlists. Disable the evaluation route outside the test deployment.

| Pilot stage | Gate |
|---|---|
| Week 1 • Historical replay | Five officers verify calculations and citations on a stratified sample. Resolve material discrepancies. |
| Week 2 • Shadow mode | Compare independent officer decisions with recommendations. No core writes. Review misses daily. |
| Week 3 • Assisted review | Enable limited submissions with mandatory human approval and daily reconciliation. |
| Week 4 • Expansion decision | Compare matched case mix, turnaround, active effort, overrides, missed flags and incorrect approvals against baseline. |

Proposed success criteria are median turnaround under two days if the baseline is comparable, 50% less active review time, complete deduction traceability and 100% human authorization. Require no deterioration in incorrect approvals or missed fraud before expansion. Load-test observed peak arrival rates and page mixes before scaling. A residency breach, duplicate submission or unexplained material payout discrepancy pauses automated processing. Disable writes, reconcile pending requests, return to the manual queue and require operations sign-off before resuming.

## 9. Walkthrough and sign-off

Demonstrate one capped claim from upload to source evidence, one inconsistent claim with a provisional payable, an officer override and a lost SOAP response recovered without duplicate payment. Show how the M7 comparison isolates changed outcomes. Explain why arithmetic and final decisions stay in reviewed code.

Before live use, resolve the approval-label conflict, rounding conventions, day-care annexure, coverage balance, M7 wording and provider residency. Track each unresolved item with an owner and evidence of resolution. The design supports starting development while these questions remain open.
