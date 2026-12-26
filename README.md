# StarrHealth

The claims workbench combines a React frontend, FastAPI, an asynchronous
worker and PostgreSQL with pgvector. See the [implementation plan](implementation_plan.md)
for the officer pilot and deployment constraints.

## Full-stack installation

Use Docker with Compose v2 and start in the repository root. On a fresh
checkout, copy `.env.example` to `.env` and set a unique `POSTGRES_PASSWORD`.
Keep the same password for the lifetime of the volume. On a Mac with Colima,
start it first. Docker builds the UI from the npm lockfile. No host Node or
Python installation is required to run the stack.

```sh
docker compose up -d --build --wait
docker compose ps
curl -fsS http://127.0.0.1:8080/health
```

Open the [officer workbench](http://127.0.0.1:8080) or
[API docs](http://127.0.0.1:8000/docs). Set `WORKBENCH_PORT` and `API_PORT`
in `.env` to change host ports. The Vite dev server is optional.

| Service | Readiness and storage |
| --- | --- |
| db | PostgreSQL accepts connections. The first start enables pgvector on a private named volume. |
| api | Initializes the claim schema using direct SQL. Health checks query the pgvector version. |
| worker | Checks the claim queue and updates a local heartbeat. The check allows a running job its processing timeout plus 30 seconds. |
| frontend | Non-root Nginx serves the compiled UI and forwards `/api/` and `/health` to FastAPI. Its health check covers both static files and the backend. |

A clean start creates an empty queue. For synthetic processing, configure
`GEMINI_KEY`, `SOAP_USERNAME` and `SOAP_PASSWORD` in the ignored `.env`.
Place the three reviewed policy PDFs in `data/policies/` using the
[policy preparation script](evaluations/prepare_policies.py) described below.
Re-run the startup command after changing settings. Missing keys prevent
live extraction or lookup. Missing policy wording prevents verified citations.
Enable `ENABLE_EVAL=true` only in an isolated synthetic evaluation deployment.

Both host ports bind to loopback. The pilot uses self-reported officer IDs.
The stack still uses external services when configured. Keep real patient
data out until identity controls and India-resident processing are verified.

Use `docker compose logs --tail=80 frontend api worker` for diagnostics.
`docker compose down` stops the stack and retains the database. Adding
`--volumes` deletes its data.

### Reproduce the clean-install check

With Git, Python 3.11+ and Docker Compose available, run:

```sh
python3 scripts/check_install.py
```

For a standalone Compose binary, set `COMPOSE_BIN` to its absolute path.
The script copies source files into a temporary directory, excludes ignored
developer data, creates an isolated Compose project with random ports and a
new volume, and clears provider credentials. It checks the frontend assets,
API proxy, disabled evaluation route, two-file upload and missing-key error.
It then supplies synthetic extraction and policy checkpoints for a worker
recovery test, checks the ₹35,000 day-care payout and audit record, and
verifies persistence after recreating the stack. If the three supplied PDFs
exist under `data/policies/`, it then mounts their copies for the full backend
regression suite. Without them it explicitly reports the skipped suite. Cleanup
targets only this disposable project. Initial image builds require network
access. The test makes no live provider calls or SOAP submissions.

## Development checks

Use Python 3.11+ locally for evaluations. The API image runs Python 3.12. Run these commands from the repository root. The tests use synthetic fixtures and mocked services. They require no API keys. The full backend suite needs all three policy PDFs under `data/policies/` for citation and review tests.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt -r evaluations/requirements.txt
.venv/bin/ruff check backend evaluations
.venv/bin/ruff format --check backend evaluations
.venv/bin/python -m unittest discover -s evaluations
docker compose run --rm --no-deps --build api python -m unittest discover -s tests
```

The Compose command requires Docker and a local database password in `.env` as described above. Keep evaluation dependencies in the local virtual environment and backend dependencies in the API image.

## Day 1, feature 2 — Explore the synthetic pack

Read the [dataset profile](docs/dataset-profile.md). To regenerate it, place the supplied archive at `data/starr_claims_v1.zip`. Keep it zipped and outside Git. Run from the project root with a Python virtual environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r evaluations/requirements.txt
.venv/bin/python -m unittest evaluations.test_explore -v
.venv/bin/python -m evaluations.explore > docs/dataset-profile.md
```

The profiler runs offline and independently of the API. It reads gold labels for aggregate checks only. It does not run OCR or submit claims.

## Day 1, feature 3 — SOAP policy lookup

Copy the SOAP settings from `.env.example`, then set `SOAP_USERNAME` and `SOAP_PASSWORD` in the ignored local .env using the supplied sandbox credentials. Recreate the API with Compose after changing credentials. This local synthetic-data endpoint has no officer authentication. Keep it on localhost.

```sh
curl -sS http://127.0.0.1:8000/api/policies/lookup \
  -H 'Content-Type: application/json' -d '{"policy_number":"STH2400074"}'
```

The route accepts a policy number in the request body to keep it out of access URLs. The first call logs in and fetches the policy. Later calls reuse the in-memory token for up to 24 lookups or 290 seconds, refreshing once on SESSION_EXPIRED. Busy and transport errors get up to three attempts per operation. Each request has a 12-second HTTP timeout.

The response includes the plan, member details, sum insured (decimal string) and first policy start date. No policy data is persisted. Missing policies return 404, invalid inputs 422, upstream protocol failures 502 and missing configuration or exhausted transient retries 503. Tests use simulated SOAP responses and require no credentials.

The API reads SOAP settings at startup. Use `SOAP_ENDPOINT_URL` for the trusted core endpoint, `SOAP_TIMEOUT_SECONDS` for HTTP timeouts, `SOAP_MAX_ATTEMPTS` for total attempts per operation and `SOAP_BACKOFF_SECONDS` for the initial retry delay. The defaults above describe the example configuration. Keep credentials in the ignored .env file. Protocol namespaces, action names, session limits and fault codes live in `backend/app/core/soap_constants.py`.

## Day 1, feature 4 — OCR benchmarking

See the [archived OCR benchmark results](docs/ocr-benchmark.md).

### Gemini structured extraction

Read the [Gemini comparison](docs/gemini-benchmark.md). From the project root with the evaluation dependencies installed:

- Offline scoring of cached Flash-Lite results — `.venv/bin/python -m evaluations.gemini_score`
- Offline tests — `.venv/bin/python -m unittest discover -s evaluations`
- Hosted extraction — set GEMINI_KEY in the ignored .env and run `.venv/bin/python -m evaluations.gemini_run`. This sends the supplied synthetic images to Google and may incur API charges. It resumes from data/ocr/gemini-3.1-flash-lite and checks the request digest before reusing results. Never commit raw caches.

The runner uses the first-party REST API through httpx. One request includes all pages for one claim. Keep the benchmark separate from production processing. Real claim data requires a verified India-only deployment boundary.

## Day 1, feature 5 — Reproducible evaluations

Run from the project root with the synthetic ZIP and the saved Flash-Lite results.

```sh
.venv/bin/python -m evaluations.run
```

This offline run uses no API credits. It writes a timestamped report under ignored `data/evaluations/`. The manifest records input and scorer hashes, model, token rates, commit and UTC start time. Use `--inr-per-usd 90` for an illustrative conversion or supply your own rate. The recorded latency and costs describe the original extraction calls. Replay itself makes no paid requests.

Names and diagnoses use case-insensitive word tokens. Dates use exact ISO strings and rupees use decimal equality. For the five populated gold fields, an incorrect prediction adds one false positive and one false negative. A missing prediction adds one false negative. Macro F1 averages the five F1 scores. Failed cases stay in the denominator. Reports list field names and claim IDs without raw field values.

### Day 5 · Evaluation hook replay

Start the Compose database and build the worker first. Use the original claims
ZIP and the saved Day 2 JSON files. These commands use a temporary PostgreSQL
schema and keep raw results in the ignored data directory.

```sh
docker compose run --rm --no-deps -T -e TEST_POSTGRES=1 -v "$PWD/data:/fixtures:ro" worker python - < evaluations/replay_hook.py > data/evaluations/hook.jsonl
.venv/bin/python -m evaluations.score_hook data/evaluations/hook.jsonl
```

The replay submits one packet at a time through FastAPI, substitutes ZIP bytes
for remote downloads, renders the original pages, checks page deduplication,
and uses cached SOAP and extraction responses. It disables clause model calls.
It checks queued, processing and ready states around the actual database queue
and worker, then scores the responses against the gold set. The index lacks
network status, so this replay uses in-network for all 60 pre-2027 admissions.
Separate API tests exercise both network values, day-care, repeated IDs,
changed inputs and duplicate bills.

On 26 December 2026 all 60 responses matched the contract. Seven claims had
flags (two duplicate bills, two total mismatches, two name/age mismatches,
one impossible date). These counts do not measure fraud accuracy.

| Gold metric | Result |
|---|---|
| Macro field F1 | 98% |
| All five fields correct | 18/20 |
| Decision accuracy | 14/20 |
| Exact payable | 14/20 |
| Mean / maximum absolute error | ₹0.107 / ₹0.56 |

The two field mismatches were CLM008 (billed total) and CLM016 (discharge
date). Six reduced payments labelled approve in the gold set remain partial
under the brief. See `data/evaluations/hook-score.json` for per-case errors.

### Live evaluation hook

Prepare a private JSON object keyed by claim ID. Each value must contain a boolean `network` and a `files` array of accessible URLs in index order. Provide all 20 entries and record the network assumption because the supplied index omits it. Use an isolated test deployment with the evaluation hook enabled and an empty run namespace. Live submissions may trigger paid extraction.

```sh
.venv/bin/python -m evaluations.run --endpoint http://127.0.0.1:8000 --inputs data/inputs.json --rules-version v1
```

The runner submits packets sequentially and polls same-origin status URLs.
It validates response keys, status transitions to a terminal result, claim type,
decision, numeric amounts, extracted field types and fraud flag structure.
The 660-second polling budget accommodates three 180-second worker attempts,
download time and retry delays. Reports record failure categories per claim. The declared rules version is report metadata. Configure that version on the server. Decision accuracy covers all 20 cases. Payable MAE and worst error use valid amounts including queries, with coverage and exact matches reported separately. Failed claims produce a nonzero exit after saving the report. The hook provides end-to-end timing only. Internal stage timing and costs require worker telemetry. Fraud scores need independent flag labels.

## Day 1, feature 6 — Process a synthetic claim

Configure SOAP credentials and GEMINI_KEY in the local .env. Start Compose as above with the API, database and worker. The API creates the claim_jobs table on startup, including for existing volumes. Keep the application on localhost. Uploads are unauthenticated and send pages to Gemini. Use synthetic data only.

With the evaluation environment and claims ZIP installed, run:

```sh
.venv/bin/python -m evaluations.demo
```

This sends the first packet to POST /api/claims/upload as multipart files with claim_id and policy_number. The optional network flag stays unknown when absent. Uploads accept readable PDF, JPEG and PNG documents with limits of 40 pages, 12 MiB for the original packet and 12 MiB for its rendered images. The API renders before returning 202. Each new job may incur model charges.

Poll the returned status_url with GET. The worker runs SOAP lookup and Gemini extraction concurrently. Ready means extraction and policy lookup completed. Decimal amounts are strings. Source references index the pages array starting at 1. Inspect printed total_billed separately from line_total. See the later sections for adjudication, review, submission and evaluation.

PostgreSQL stores rendered pages, filenames, policy details and results until manually cleared. Reusing an ID with the same ordered bytes, policy and network flag returns its existing job, even if failed. Changed inputs return 409. A worker can reclaim a job after five minutes. See processing recovery below. The demo checks the returned fields locally against gold after processing.

## Day 2, feature 1 — Page classification and structured extraction

The demo now uses CLM001-v2 to preserve the original Day 1 job. Existing IDs return their saved results. For new uploads the worker uses one Flash-Lite request per attempt and records `result.extraction_version` as `pages-v2`. The standalone Day 1 scorer still measures the original benchmark schema.

- Top-level `pages` maps packet positions to the uploaded filename and original file page. Page numbers start at 1.
- `result.extraction.pages` retains observations for each bill, discharge summary, prescription, ID or other page. Lab reports use subtype `lab_report`. Missing evidence remains null.
- `result.extraction.sources` maps each consolidated field to a packet page. The first populated discharge observation supplies clinical and patient fields when available. The first bill total takes priority for total billed. Otherwise use the first populated observation in input order. Conflicting values remain on their respective pages.
- `result.extraction.lines` contains categorized charges with bill page references. Categories are descriptive. Policy exclusions and financial eligibility require separate rules.

The worker rejects missing, repeated or out-of-order page numbers and charges pointing outside bill pages. This validates reference structure only. Cross-document conflict detection and duplicate matching remain separate work.

### Gemini configuration

Set `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS` and `GEMINI_KEY` in the root `.env`. The worker and benchmarks require an explicit model. The example file selects Gemini 3.1 Flash-Lite. The request timeout defaults to 90 seconds. Exported environment variables take precedence. Recreate the worker after changes with `docker compose up -d --build worker`. Benchmark caches are separate for each model. The existing cost estimates use Flash-Lite rates.

## Day 2, feature 2 — Within-claim page deduplication

New jobs use `pages-v3`. The worker hashes each rendered page's dimensions, color mode and decoded pixels. The first occurrence goes to Gemini. Later copies reuse its observations and carry a one-based `duplicate_of` pointer to the original page. All uploads stay available in PostgreSQL. Field and charge references use original packet positions. Repeated pages do not create additional charges or fraud flags. A changed pixel, rotation or lossy recompression may prevent a match. Cross-claim bill matching is a separate fraud check.

For example, CLM007 repeats page 1 at page 2. The status result includes `result.deduplication` with input_pages, unique_pages and duplicates. Earlier saved jobs such as CLM001-v2 keep their original results. Use a fresh claim ID to exercise the new worker.

Run the production renderer and matching logic on the synthetic ZIP offline:

```sh
.venv/bin/python -m evaluations.deduplication
```

The 60-claim pack yielded 12 repeated pages across 12 claims. This leaves 274 of 286 pages for extraction. The benchmark measures page counts only.

## Day 2, feature 3 — Cross-document reconciliation

New worker results include `result.reconciliation`. Each field has a selected value, page, reason, status and evidence list. Page numbers refer to original upload order. Repeated pages stay visible in extraction but do not count as independent evidence. Existing saved jobs remain unchanged.

Clinical fields prefer discharge summaries. Bill totals, bill numbers and hospital names prefer bills. First available evidence breaks ties. For hospital comparisons only bills and discharge summaries establish the admitting hospital. Other providers remain visible as context. Policy member names are compared with the documented patient name. Age at admission is calculated from policy DOB when possible.

Name comparison tolerates punctuation, case and reordered words. Initials, similar spellings (similarity at least 0.85) and differing non-ASCII names go to manual review. This heuristic needs validation for dependents and multilingual records. It does not transliterate names. Review is also requested for conflicts, missing required fields, incomplete charge totals and quality flags. The signed difference is printed total minus summed charges. Flags are review signals and never determine eligibility on their own.

### Cross-claim bill review

The worker indexes original bill pages when a claim becomes ready. A later claim
gets `duplicate_bill` for identical rendered pixels or a normalized hospital and
bill number supported by either matching discharge date and total or a similar
image without conflicting discharge dates. The image threshold is provisional.
A reused hospital bill number is compared with its first indexed owner only.

`result.duplicate_bills` links the current page to the earlier claim ID and page
and records the match reason. Check `result.reconciliation` for conflicting
identity observations, date evidence and the signed difference between the
billed total and line sum. A flag requests officer review and never rejects a
claim. Existing ready claims are not backfilled.

With the Compose database running, run the backend suite including the
isolated PostgreSQL concurrency test with
`docker compose run --build --rm --no-deps -e TEST_POSTGRES=1 worker python -m unittest discover -s tests`.

### Processing recovery

SOAP lookup and Gemini extraction run concurrently. Each saves its validated
output in PostgreSQL independently. Poll `GET /api/claims/{claim_id}` for
`saved_steps`, lifetime `attempts`, status and any error code. A ready claim
keeps the final result and clears temporary checkpoints.

Transient failures and 180-second processing timeouts allow up to three
attempts, five seconds apart. If a worker stops, another worker can reclaim
the job after its five-minute lease expires. Old attempts cannot overwrite
newer work. Automatic recovery reuses saved responses and reruns local
reconciliation and fraud checks. A crash before a response is saved can
still result in another provider call and charge.

After resolving a failure, use `POST /api/claims/{claim_id}/retry` to start a
new three-attempt cycle on the same inputs. Manual retries refresh the policy.
Extraction is reusable only with the same model and extraction version.
Bump `EXTRACTION_VERSION` when changing extraction prompts or schema.
The endpoint returns 202 with the status URL, 404 for an unknown claim and
409 for any claim that is not failed. Keep this unauthenticated demo local.

### Day 2 full synthetic benchmark

Start the API and worker against a clean local test database to avoid matches
against previous uploads. With the synthetic ZIP in `data/`, run the following
from the repository root.

```sh
.venv/bin/python -m evaluations.batch
.venv/bin/python -m evaluations.batch_score
```

The first command uses the configured Gemini account and read-only SOAP sandbox.
It leaves network status unknown, preserves document order and polls at 300 ms.
Each response is cached under ignored `data/evaluations/day2/`. Keep that
directory paired with the same database and dataset when resuming. Reusing a
server job without its local cache measures retrieval time. For a fresh
benchmark use a separate database and cache. The runner pauses on three
failures per lane. To speed up a running forward scan, use three workers and
start one additional runner each with `--reverse-lane 0` and `--reverse-lane 1`.
The reverse scans stop at existing jobs. Stable claim IDs prevent duplicate jobs.

The second command scores saved results offline and writes `report.json` in
the cache directory. It uses only the 20 gold rows for field metrics. The
two explicitly documented anomalies are positive checks. Remaining claims
have no complete fraud labels. Stage timings measure successful first attempts
including checkpoint writes. Policy and extraction overlap. Total latency
includes upload, queueing, retries and polling. The cost estimate covers
recorded successful Gemini responses at standard rates and an illustrative
₹90 per USD. It excludes infrastructure, taxes, credits and any unrecorded
usage on failed attempts.

See the [Day 2 benchmark results](docs/day2-benchmark.md).

### Day 3 inpatient rules

Newly processed claims expose `result.adjudication` at the normal status URL.
The worker retains the original evidence, version, plan wording SHA-256 and
page, clause references, assumptions, review reasons and line breakdown.
Amounts are decimal rupee strings. The recommendation is provisional. No
decision is submitted to the core. Existing ready jobs remain unchanged.

[Rules, replay results and limitations](docs/day3-rules.md)

## M7 · Admission-based rules from 1 January 2027

The backend exposes claim type, network status, decision reason and provisional
payment under `result.adjudication` on `GET /api/claims/{claim_id}`. The workbench shows
the deduction order for the whole claim and each line. Saved rulings without
order metadata retain the original display order.

For admissions from 1 January 2027, apply the annual balance cap before the
combined co-pay. For a Senior non-network claim with ₹50,000 eligible and
₹30,000 remaining, the corrected result is ₹21,000 (previously ₹30,000).
If no remaining balance is supplied, the estimate assumes the full sum
insured and flags that assumption for verification before settlement.

An explicit network flag wins. Otherwise set the optional environment variable
`HOSPITAL_NETWORK_JSON='{"City Hospital":true,"Hill Clinic":false}'` to supply
a hospital directory. Names match after case and punctuation normalization.
An unmatched 2027 hospital produces a query with the plan-only estimate.
Send `PATCH /api/claims/{claim_id}/network` with `{"network": false}` or
`{"network": true}` to resolve an unknown status once and recalculate under a database row lock.
The original recommendation is retained. No extraction or SOAP calls repeat.

Set `ENABLE_EVAL=true` in the ignored .env and recreate the API and worker
with `docker compose up -d --build --wait`. The hook is off by default.
POST `/api/eval/claims` accepts claim_id, policy_number, files and a required
boolean network. Supply direct public HTTP(S) file URLs on standard ports
without redirects. The response contains only status_url. Poll that path.
The ready result contains decision, numeric payable_amount, fields, fraud_flags
and claim_type (`inpatient` or `daycare`). Use only synthetic files locally.

### Before and after

Each synthetic case starts with ₹50,000 billed. Before uses the original rules
on identical inputs. Query amounts are provisional. The marked case has
₹10,000 room rent and ₹40,000 doctor fees, deliberately included to test
the waiver. The last case spans the year boundary.

| Case | Before | M7 |
|---|---|---|
| Family, same-day dialysis | query ₹50,000 | approve ₹50,000 |
| Family, discharge marked day-care, overnight | partial ₹30,000 | approve ₹50,000 |
| Family, non-network inpatient | approve ₹50,000 | partial ₹42,500 |
| Senior, non-network inpatient | partial ₹40,000 | partial ₹35,000 |
| Smart, age 61, non-network day-care | query ₹45,000 | partial ₹37,500 |
| Senior, non-network cataract day-care | query ₹24,000 | partial ₹21,000 |
| Smart, age 60, non-network inpatient | approve ₹50,000 | partial ₹42,500 |
| Senior, non-network admission 31 Dec 2026 | partial ₹40,000 | partial ₹40,000 |

All eight expected outcomes passed. Replaying all 60 saved extractions kept
60/60 decisions, amounts and line breakdowns identical. On the 20 gold
claims both versions scored 14 exact amounts, ₹0.107 MAE and 70% decision
agreement. The [existing approval discrepancy](docs/day3-rules.md) remains.
The new cases exercise structured inputs. They do not measure recognition
of day-care labels on unseen scans. A same-day or marked case with an
unrecognized procedure or conflicting duration goes to officer review.

```sh
docker compose run --rm --no-deps worker python -m tests.test_m7
docker compose run --rm --no-deps -T -e TEST_POSTGRES=1 worker python -m unittest discover -s tests
docker compose run --rm --no-deps -T -v "$PWD/data/evaluations/day2:/batch:ro" worker python - < evaluations/replay_rules.py > data/evaluations/rules-m7.json
```

### Queue rollout

Build and test first. Let old active workers finish before replacement and
keep the PostgreSQL volume. The local rollout had no active or queued jobs.
Pending jobs keep their inputs, network flag, attempt counter and checkpoints.
Select the version from admission at processing time, never upload or retry
time. A missing admission date requires review. The new extraction schema
captures the verbatim stay label. Matching-model pages-v3 checkpoints with
pre-cutoff admission remain reusable. For later or undated packets the
worker refreshes extraction to obtain the label. A saved policy remains
usable. Expired attempts cannot overwrite the current worker. The database
integration test simulates lease expiry on both sides of the cutoff.

### Day 3 · Policy interpretation and citations

With the supplied ZIP in `data/`, run `.venv/bin/python -m evaluations.prepare_policies`
before starting Compose. It checks the three policy SHA-256 hashes and installs
only those PDFs under ignored `data/policies/`. The API and worker mount that
directory read-only. Set `ENABLE_CLAUSE_LLM=true` in the ignored .env for
synthetic Gemini interpretation and run `docker compose up -d --build --wait`.
The example configuration leaves this paid step off. The stage reuses
GEMINI_MODEL and GEMINI_KEY. Keep real claim data out of this hosted demo.

Newly processed claims expose `result.policy_evidence` on the ordinary claims
API. The evaluation hook stays unchanged. The evidence object includes plan,
wording filename, digest, page, rules version, clause texts and links from
one-based line IDs to clause numbers. M7 is identified as a separate client
amendment. Clinical observations link to the claim document page. No existing
ready jobs are rewritten.

The three one-page PDFs each have 16 numbered clauses. The worker selects by
plan and hash before direct clause lookup. There is no embedding service.
Gemini receives up to 12 selected descriptions, procedure and diagnosis values,
source references and candidate clauses. It selects a policy term or abstains.
The backend displays a fixed interpretation for the selected clause. No model
prose, amounts or recommendations are accepted. A verified finding requires a
known observation, permitted clause, verbatim policy phrase and matching
source words or reviewed alias. PDF whitespace is normalized.

Use `policy_evidence.requires_review` for advisory follow-up. Uncertain or
skipped observations, missing or changed PDFs, provider timeouts and invalid
responses cannot change the calculated amount or decision. An unavailable
model still permits deterministic citations when the PDF verifies. Valid
model responses are checkpointed and revalidated on retry. A term match
cannot establish clinical eligibility or replace officer review.

#### Reproduce the citation checks

After the Day 2 batch and M7 replay, run the offline audit and optional
synthetic model evaluation.

```sh
docker compose run --rm --no-deps -T -v "$PWD/data/evaluations:/reports:ro" worker python - < evaluations/replay_clauses.py
docker compose run --rm --no-deps -T worker python - < evaluations/clause_eval.py
```

The second command makes one Gemini request. Add `-e LIVE_CLAUSE_EXAMPLE=1`
before `worker` in the first command to also test one live interpretation
using saved CLM012 inputs, with ENABLE_CLAUSE_LLM enabled.

- Offline coverage was 609 of 609 lines on 60 claims. This checks trace
  references against the reviewed wording, not the correctness of every charge.
- The initial eight-example test matched 7/8. A correct policy quotation about
  room rent was irrelevant to a patient's dinner. After adding the independent
  source check, the rerun matched 8/8, including two abstentions. These are
  development examples, not a held-out accuracy estimate.
- CLM012 linked bill line 11 on page 5 to 5.1, and the procedure and diagnosis
  on page 3 to 4.3 and 3.2. The provisional amount stayed ₹40,000.

### Day 3 · Eligibility evidence

New packets use `pages-v5` in the existing extraction request. Each recorded
observation carries a page and a short model-transcribed quote. See
`result.reconciliation.eligibility` for resolved values, sources and
unresolved fields. Duplicate pages are ignored. A missing accident answer
remains unknown. An explicit negative answer is preserved.

The rules use illness onset, accident status, continuous coverage start,
number of operated eyes, stated hours and admission/discharge times.
Conflicts, malformed facts and incomplete overnight timestamps trigger review.
Two timestamps allow an exact duration check. Without either timestamp or
stated hours, the pre-existing overnight assumption remains visible.
Document-reported cosmetic treatment, self-inflicted injury or treatment
outside India requires review before denial. Verify transcribed statements
against their pages. Remaining annual cover and listed day-care eligibility
are not inferred from uploaded documents.

Previously saved results remain unchanged. Active v4 checkpoints and compatible
pre-2027 v3 checkpoints resume with the facts they already contain. Replaying
the 60 historical packets preserved all decisions, amounts and line breakdowns.

Run the optional two-page synthetic Gemini check with
`docker compose run --rm --no-deps -T worker python - < evaluations/eligibility_demo.py`.
It makes one provider request. The fixture spans 16:00 to 09:00 the next day.
The expected result is 17 hours and a query for day-care eligibility.

### Day 4 · Claims management API

The local [API documentation](http://127.0.0.1:8000/docs) includes the claims
management routes. Use only synthetic data. Authentication, owner permissions,
and production permissions are separate work.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/claims` | Queue summaries with total, page, page_size and items |
| GET | `/api/claims/{claim_id}/details` | Queue metadata, saved result and ordered source links |
| GET | `/api/claims/{claim_id}/pages/{page_number}` | Rendered PNG in original upload order, starting at 1 |
| PATCH | `/api/claims/{claim_id}/owner` | Assign, transfer or release a claim |
| GET | `/api/claims/metrics/summary` | Counts and processing times for all matching claims |

The existing claim status and evaluation routes retain their contracts.
A page link uses the packet's page_number. The source page field is the
page within its original file. The images are the stored renderings used
for extraction. The original PDF and JPEG bytes are not retained.

Use `q` for a case-insensitive literal substring of claim ID, policy number,
patient name or hospital. Combine with `status`, `decision`, `claim_type`,
`review_status`, `owner`, `unassigned`, `network`, `flagged` and `fraud_flag`.
All filters also apply to metrics. Network false selects confirmed non-network
claims and excludes unknowns. Queue pages start at 1 with 25 rows by default
and a maximum of 100. Sort by created_at (default), finished_at, claim_id,
patient_name, total_billed or payable_amount. Order defaults to desc with
claim ID breaking ties and missing values last.

```sh
curl 'http://127.0.0.1:8000/api/claims?status=ready&flagged=true&page=1&page_size=10&sort=created_at&order=asc'
curl 'http://127.0.0.1:8000/api/claims/metrics/summary?status=ready'
```

For assignment, send `{"expected_owner":null,"owner":"officer-1"}`. Supply
the displayed owner for subsequent changes and set owner to null to release.
A stale assignment returns 409. Unknown claims return 404.

Review status is derived. Active jobs are pending, failed jobs are failed,
and completed jobs with outstanding checks, fraud flags, advisory review,
queries or missing recommendations need review (`needs_review`). Other
recommendations are `awaiting_approval`. Final review states are documented below.

Queue time runs from upload persistence to the first worker pickup. Processing
time includes retries and recovery until completion. Turnaround measures
upload persistence to ready, excluding officer action and SOAP settlement.
The aggregate reports mean, median and p95 turnaround in seconds. Use
`timed_ready` as the sample count. Earlier jobs without timestamps remain
visible and are excluded from timing aggregates. Empty samples return null.

### Day 4 · Audit trail

Use `GET /api/claims/{claim_id}/audit?limit=50&after=0` to read the timeline.
Events are oldest first. Pass a non-null `next_after` back as `after` to
retrieve the next page. The default limit is 50 and the maximum is 100.
A known claim with no events returns an empty list. Unknown claims return 404.
Existing jobs receive a correlation ID during initialization. History starts
when auditing is installed. Earlier activity is not reconstructed.

The [audit schema](backend/app/db/audit.sql) defines storage and write protection.
The [event trigger](backend/app/db/audit_events.sql) decides when to record an
event. The [summary functions](backend/app/db/audit_summaries.sql) select the
fields and deduction totals included in history.

PostgreSQL appends an event in
the same transaction as each accepted state transition. A rolled-back write,
stale worker, repeated upload or unchanged assignment creates no extra history.
The claim correlation ID spans attempts. Each event has an ID, UTC timestamp,
attempt, event type, actor type, actor ID, reason and selected before/after data.

| Activity | Recorded events |
|---|---|
| Intake and worker pickup | claim_queued, processing_started |
| Policy, extraction and interpretation checkpoints | checkpoint_saved |
| Failure and recovery | processing_failed, retry_scheduled, retry_requested |
| Fraud checks, evidence and provisional pricing | evidence_checked, recommendation_ready |
| Officer actions | owner_changed, network_confirmed |

Completion records include evidence hashes, versions, flags, provisional
payment and deduction totals. Hashes of PostgreSQL JSONB text identify
snapshots. These summaries do not replace a full versioned document store.
No raw documents, provider payloads or model prompts are copied to history.

Assignment, network confirmation and manual retry accept optional
`X-Officer-ID` and `X-Action-Reason` headers. Use non-sensitive operational
reasons only. IDs are self-reported and missing IDs remain null. Attribution
is scoped to the transaction so pooled connections cannot carry it forward.

The database rejects direct insert, update, delete and truncate operations
on claim_events. A privileged database owner can still change triggers.
Keep the unauthenticated API local to the synthetic pilot. Production
deployment needs authenticated identities, authorized history access,
separate migration and runtime credentials, and protected retention.
Officer review events are described below. Core submission transitions also appear in the audit trail.

### Day 4 · Officer approval, corrections and overrides

Use only synthetic data. The pilot requires a self-reported `X-Officer-ID`
for review. It checks the assigned owner where present. Production authentication and role enforcement remain separate work.

1. Read `GET /api/claims/{claim_id}/details`. Check the recommendation, flags,
   supporting evidence and current revision.
2. Send one action to `POST /api/claims/{claim_id}/review` with the revision
   you read and the officer header. The table shows independent examples.
3. Inspect the response before taking another action. Every accepted change
   advances the revision. HTTP 409 means refresh the claim or resolve the
   workflow conflict. Invalid amounts, targets and missing reasons return 422.

| Action | Example JSON body |
|---|---|
| Accept the recommendation, including a recommended partial or rejection | `{"revision":0,"action":"approve"}` |
| Request more evidence | `{"revision":0,"action":"request_evidence","reason":"Verify missing discharge time"}` |
| Resolve an open evidence request | `{"revision":1,"action":"resolve_evidence","reason":"Checked signed discharge summary"}` |
| Correct a page and its bill line | `{"revision":0,"action":"correct","reason":"Verified invoice","changes":[{"target":"page","index":1,"field":"total_billed","value":"45000.00"},{"target":"line","index":1,"field":"amount","value":"45000.00"}]}` |
| Correct an eligibility observation on page 2 | `{"revision":0,"action":"correct","reason":"Checked duration","changes":[{"target":"eligibility","index":2,"field":"stay_hours","value":"17","quote":"Duration 17 hours"}]}` |
| Recalculate from saved evidence, including older jobs without recommendations | `{"revision":0,"action":"recalculate","reason":"Apply current engine to saved packet"}` |
| Override the decision or amount | `{"revision":0,"action":"override","decision":"partial","payable_amount":"36000.00","reason":"Verified deductible adjustment"}` |

Page and line indexes start at one in the original packet and extracted line
array respectively. Correct the original occurrence of a duplicate page.
Corrections replace existing observations, recompute source selection, checks,
applicable bill matches, policy rules and deterministic citations. They also
address a pending evidence request. Recalculation uses stored data, so it
cannot recover missing documents. Previous model interpretations stay in
their original revision. Neither action finalizes a recommendation or makes
provider calls. Evidence requests record an internal state without sending messages.

Ordinary approval cannot accept a query or a fraud hold. Advisory policy
warnings require a reason. Overrides require an explicit outcome and reason.
A rejection pays zero, a partial payment is positive and below billed, and
approval pays the full bill. Payment cannot exceed the sum insured. A 2027
payment requires known network status. These checks do not confirm remaining
annual balance. Final officer decisions are locked in this workflow.

Queue fields `decision` and `payable_amount` remain provisional. Read
`final_decision`, `final_payable_amount` and `result.review` for the officer's
outcome. Filter by final_decision or review_status. Metrics include final
turnaround from intake, approval and override counts, and override rate
among finalized claims. The evaluation hook continues reporting automated results.

Use `GET /api/claims/{claim_id}/revisions/{revision}` for the original result
(revision 0) or a saved revision. Full snapshots contain sensitive evidence.
The [review trigger](backend/app/db/review.sql) stores them separately from
audit summaries. Revision, current result and audit event commit together.

### Day 4 · SOAP decision submission and reconciliation

Approval and override finalize a local decision. Sending it requires a separate
action. The evaluation hook never queues a core submission. Use synthetic claims
only while officer identity is self-reported.

Under `/api/claims/{claim_id}`, both POST requests require the final reviewing
officer's `X-Officer-ID` and the current revision, for example `{"revision":1}`.

| Method and path | Effect |
| --- | --- |
| POST `/submission` | Queue the saved final decision and amount. Repeating the request returns the same submission. |
| GET `/submission` | Read local state, request ID, receipt, last observed core status and error. Returns 404 before submission. |
| POST `/submission/reconcile` | Schedule a read-only check for a failed, conflicting or reconciled submission. |

HTTP 202 acknowledges local scheduling. Poll through `queued`, `processing`
and `retry`. Investigate `conflict` or `failed` before taking further action.
A failed request can still have reached the core. Use reconciliation to check.

The worker checks GetClaimStatus before sending. Only PENDING with empty
reference and amount allows a write. PostgreSQL stores the request ID before
the first attempt. Retries reuse it. Once a receipt is stored, all checks are
read-only. A pre-existing record blocks submission.

A reconciled result checks amount and reference against the receipt and
accepts a matching decision status. The sandbox also returns `RECORDED` followed by `DECIDED`. This pair requires a matching saved reference and amount. The status lookup does not return the decision code. If both responses report the same generic
success status, the core has not independently confirmed the decision code.
After a lost receipt, a matching explicit decision and amount can recover the
reference. GetClaimStatus cannot prove which request created that record.

The PostgreSQL suite uses simulated SOAP responses for submission tests.
No live core writes are required.

### Day 4 · Officer claims queue

Start the API on 127.0.0.1 port 8000. From `frontend/` with Node 22.12+
run `npm ci` and `npm run dev`. Open http://127.0.0.1:5173.
Vite proxies /api to the local backend. Use only synthetic claims in this
unauthenticated pilot. Fonts and icons are bundled locally.

Summary cards show queue-wide totals. Selecting one replaces the current
filters. Search matches claim ID, policy number, patient or hospital.
Select a claim ID to expand its summary. On narrow screens each row keeps the
billed amount, review status and Open link visible. The queue refreshes every two seconds during active processing
and every 30 seconds when idle.

Run `npm run build` for type checking and production assets. With the dev
server running on port 5173, Chrome installed and the synthetic queue loaded
(more than ten claims including flagged and ready cases), run `npm test`.
To exercise the compiled Docker UI on a populated database, run
`WORKBENCH_PORT=8080 npm test` from `frontend/` instead.
The browser test uses live local reads and simulates active processing for
the polling check. It does not modify claims.

### Day 5 · Upload a claim

Choose **Upload claim** in the claims queue. Enter a unique claim ID and the
policy number. Both accept 1–64 letters, digits, hyphens or underscores.
Choose the hospital network status or leave it unknown for directory lookup.
Drop or browse for synthetic PDF, JPEG and PNG files. Check their order and
remove unwanted files before selecting **Upload and process**. The API limits
each packet to 40 pages and 12 MiB, both before and after rendering. Uploads
can incur Gemini charges.

The workbench opens the claim immediately and polls every two seconds while
queued or processing. Completed policy and extraction steps appear as they
are saved. You can leave the page and reopen it from the queue. If processing
fails, use **Retry processing** to reuse the uploaded packet. If the initial
connection drops, resubmit the same ID, policy, network choice and ordered
files. Different inputs for an existing ID return a conflict.

Run `WORKBENCH_PORT=8080 node tests/upload.mjs` from `frontend/` with the
synthetic day2-CLM001 fixture loaded. The test intercepts upload and retry
requests and simulates the status changes.

### Day 4 · Claim detail

Choose **Open** on a queue row. Select a page number next to a field or bill
item to view the corresponding scan. Expand a field's sources to compare
observations. Policy records can have no document page. The API provides
page references without text coordinates, so the viewer marks the selected
page and leaves the scan unannotated.

Use the page selector for the full packet, including duplicates. Zoom,
rotation and reset affect only the preview. Changing pages resets the view.
Return via **Claims queue** to preserve filters and pagination in the same
session. The detail browser test uses the synthetic CLM029 packet.

### Day 4 · Adjudication view

Open a claim and select **Adjudication**. Compare the printed bill, item
total, deductions, provisional payable and any final officer decision.
Expand an item to open its bill page and read the applied rules and matching
policy clauses. Check the separate M7 amendment for newer admissions.
Fraud signals indicate checks for the officer. A query remains unresolved
even when the rules engine supplies a provisional amount.

For older ready claims with page extraction and no adjudication or review,
GET details can return a separate `preview`. This uses local deterministic
rules, the admission date, stored policy data and pinned policy wording.
It never runs the LLM, creates a revision, changes queue totals or submits
to SOAP. A preview cannot be approved as a stored recommendation. Incomplete
packets may have no preview. A missing or mismatched wording version leaves
the policy text unavailable.

The browser tests use day2-CLM001, a flagged claim and a simulated officer
decision with mismatched policy evidence. Run `npm test` from frontend with
the local services running.

### Day 4 · Officer actions

Open **Officer actions** on a ready claim. Enter the pilot officer ID.
The ID is self-reported and shared in memory with the queue until page reload. Open an unassigned claim and choose **Assign to me** beside **Officer actions** to confirm your ID. The queue refreshes if another officer claimed it first. Use synthetic data only.

- For older packets, choose **Recalculate and save** to create a saved
  recommendation. Inspect the updated adjudication before finalizing.
- **Correct extraction** saves one page field, bill item field or quoted
  eligibility observation per revision. Select the original document for
  a duplicate page. The API recalculates dependent amounts.
- **Request evidence** records an internal request without sending a message.
  Record the resolution when evidence arrives. For an unresolved 2027
  hospital network, confirm the status and check the revised co-pay.
- Accepting a recommendation locks the displayed decision, including a
  partial payment or rejection. Overrides require a decision and reason.
  Stale revisions require reloading the claim before retrying.
- Only the final reviewing officer can authorize **Submit to core**.
  The separate confirmation queues a real SOAP write to the configured
  endpoint. **Recheck status only** performs read-only reconciliation.

The browser test intercepts officer writes, including submission. Backend
integration tests exercise persistence with isolated test claims.

### Day 4 · Audit trail and operational metrics

Open **Operations** from the header for all-time, queue-wide figures.
Queue filters do not change this dashboard. Recommendation turnaround
runs from intake to processing completion. Final turnaround ends at the
officer decision and excludes SOAP settlement. Override rate divides
overrides by finalized claims. Missing measurements appear as a dash.

`GET /api/claims/metrics/officers` groups audit events by self-reported
officer ID. Claims are distinct within each group. Actions include all
officer events, including assignments and submission authorizations.
Timed actions are the subset of saved reviews with browser timing data.
Active time is their sum, estimated from focused claim viewing in the
current revision. Counting pauses after 60 seconds without interaction.
Unsaved sessions, network confirmations, SOAP actions and older records
do not contribute. Treat timing as a pilot estimate.

In claim details, **Audit trail** loads events in chronological order with
UTC timestamps. Filter the loaded history by actor type or load another
page. Expand event details to see recorded state and evidence references.
**Compare corrected values** reads the two saved revisions on demand.
It displays only changed fields. The revision API returns sensitive claim
data, so keep this unauthenticated pilot local and synthetic.
