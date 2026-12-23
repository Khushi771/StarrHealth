# StarrHealth

Day 1, feature 1 provides a FastAPI health endpoint backed by PostgreSQL 16 and pgvector. Claims processing is planned in [the implementation plan](implementation_plan.md).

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
