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
