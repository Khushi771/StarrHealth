# StarrHealth

StarrHealth currently supports PostgreSQL health checks, read-only SOAP policy lookup async synthetic claim processing and offline benchmarks. The [implementation plan](implementation_plan.md) describes the planned claims workflow.

## Development checks

Use Python 3.11+ locally for evaluations. The API image runs Python 3.12. Run these commands from the repository root. The tests use synthetic fixtures and mocked services. They require no API keys or claims archive.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt -r evaluations/requirements.txt
.venv/bin/ruff check backend evaluations
.venv/bin/ruff format --check backend evaluations
.venv/bin/python -m unittest discover -s evaluations
docker compose run --rm --no-deps --build api python -m unittest discover -s tests
```

The Compose command requires Docker and a local database password in `.env` as described below. Keep evaluation dependencies in the local virtual environment and backend dependencies in the API image.

## Start locally

Start Docker. For a fresh checkout, copy `.env.example` to `.env` and replace the placeholder with a unique local password. Keep the same password for the lifetime of the database volume.

```sh
docker compose up --build --wait
curl http://127.0.0.1:8000/health
docker compose exec api python -m unittest discover -s tests -v
docker compose down
```

On the development Mac, start Colima with `colima start` if needed. When the Compose plugin is unavailable, replace `docker compose` above with `.tools/docker-compose-darwin-aarch64` if the local binary is present.

## How it works

- Compose starts a private database and runs `backend/app/db/init.sql` once on an empty volume to enable vector support. The named volume survives shutdown.
- `backend/app/core/config.py` reads connection settings from the environment. Compose passes them to the API.
- `backend/app/main.py` creates one asyncpg connection pool for the application and closes it on shutdown.
- `backend/app/api/health.py` asks PostgreSQL for the installed vector version through `backend/app/db/connection.py`. A healthy response returns HTTP 200. Database failure or a missing extension returns HTTP 503.
- Open [API docs](http://127.0.0.1:8000/docs) to try the route. Rebuild after source changes.

This setup is for local development with synthetic data. It uses direct SQL. No claim tables or migration framework are included yet.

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

### Live mode once the evaluation hook is deployed

Prepare a private JSON object keyed by claim ID. Each value must contain a boolean `network` and a `files` array of accessible URLs in index order. Provide all 20 entries and record the network assumption because the supplied index omits it. Use an isolated test deployment with the evaluation hook enabled and an empty run namespace. Live submissions may trigger paid extraction.

```sh
.venv/bin/python -m evaluations.run --endpoint http://127.0.0.1:8000 --inputs data/inputs.json --rules-version v1
```

The runner submits packets sequentially and polls the returned URLs. The declared rules version is report metadata. Configure that version on the server. Decision accuracy covers all 20 cases. Payable MAE and worst error use valid amounts including queries, with coverage and exact matches reported separately. Failed claims produce a nonzero exit after saving the report. The hook provides end-to-end timing only. Internal stage timing and costs require worker telemetry. Fraud scores need independent flag labels.

## Day 1, feature 6 — Process a synthetic claim

Configure SOAP credentials and GEMINI_KEY in the local .env. Start Compose as above with the API, database and worker. The API creates the claim_jobs table on startup, including for existing volumes. Keep the application on localhost. Uploads are unauthenticated and send pages to Gemini. Use synthetic data only.

With the evaluation environment and claims ZIP installed, run:

```sh
.venv/bin/python -m evaluations.demo
```

This sends the first packet to POST /api/claims/upload as multipart files with claim_id and policy_number. The optional network flag stays unknown when absent. Uploads accept readable PDF, JPEG and PNG documents with limits of 40 pages, 12 MiB for the original packet and 12 MiB for its rendered images. The API renders before returning 202. Each new job may incur model charges.

Poll the returned status_url with GET. The worker runs SOAP lookup and Gemini extraction concurrently. Ready means extraction and policy lookup completed. Decimal amounts are strings. Source references index the pages array starting at 1. Inspect printed total_billed separately from line_total. Only impossible dates and arithmetic discrepancies are checked so far. No payable calculation, officer approval, decision submission or evaluation hook is included.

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
