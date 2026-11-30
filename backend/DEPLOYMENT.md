# Backend Docker deployment

This deployment runs the FastAPI backend in Docker and stores ChromaDB in a
named Docker volume. PostgreSQL remains external (Neon). The image does not
contain credentials, the existing ChromaDB index, or a database service.

## Requirements

- Docker Engine with the Compose plugin.
- Docker Compose plugin v2.0 or later.
- A production environment file at the repository root named `.env`.
- A Neon PostgreSQL database and valid provider credentials.

The backend dependency file currently specifies minimum versions rather than
an ARM64-verified lock. The image uses Python 3.12.10 on Debian Bookworm and
installs compiler tools in a discarded build stage to support packages that
may need native compilation. Test the image build on an ARM64 host before
considering the Oracle Ampere target verified.

## Configure the backend

Create the root `.env` from `.env.example` and replace every development value.
Do not commit this file. Compose requires a non-empty `SECRET_KEY` and
`BACKEND_CORS_ORIGINS` before it starts. The application also rejects a
default or shorter than 32-character key in production and rejects missing,
wildcard, or non-HTTPS CORS origins. Generate a high-entropy key, for example
with `openssl rand -hex 32`. Enter the exact Cloudflare Pages site origin
(scheme and hostname only; no path or trailing route), not a wildcard:

```dotenv
SECRET_KEY=<at-least-32-character-high-entropy-random-secret>
DATABASE_URL=<Neon SQLAlchemy async URL using postgresql+asyncpg>
DATABASE_URL_SYNC=<Neon synchronous PostgreSQL URL, for tooling>
BACKEND_CORS_ORIGINS='["https://your-project.pages.dev"]'
GROQ_API_KEY=<Groq key>
GEMINI_API_KEY=<Gemini key>
```

`DATABASE_URL` is used by the application, Alembic, and the LangGraph Postgres
checkpointer. Ensure the Neon connection URL includes the TLS parameters
required by your Neon connection settings. `DATABASE_URL_SYNC` is retained for
tooling; the current Alembic environment reads `DATABASE_URL`.

Compose sets `ENVIRONMENT=production`, `DEBUG=false`,
`CHROMA_PERSIST_DIRECTORY=/app/Data/chroma_db`, and
`DOCUMENTS_DIRECTORY=/app/Data/documents`. The directory setting remains
overridable through application settings/environment configuration.

## Preserve existing ChromaDB data

The Compose service mounts the named volume `chroma_data` at
`/app/Data/chroma_db`. This keeps the collection across container replacement
and restart. The repository's local index is intentionally excluded from the
image and build context; this deployment will not reset or re-index it.

Before first startup, copy the complete existing `Data/chroma_db` directory to
the VM and seed the named volume while the backend is stopped. For example,
from the repository root on the VM, with the index present at `Data/chroma_db`:

```sh
docker volume create taskflow-ai_chroma_data
docker run --rm \
  --user 0:0 \
  -v taskflow-ai_chroma_data:/volume \
  -v "$PWD/Data/chroma_db:/source:ro" \
  python:3.12.10-slim-bookworm \
  sh -c 'cp -a /source/. /volume/ && chown -R 10001:10001 /volume'
```

Compose declares the project name as `taskflow-ai`, so the named volume above
matches this Compose project. Run the one-off copy as root so it can write to
a fresh root-owned named volume, then set ownership to the backend's UID/GID
10001. The backend container itself continues to run as UID/GID 10001. Seed an
empty volume before first startup; preserve a backup of the source index and
copy all SQLite and index files together. Do not repeat the seed over an active
or populated volume, and do not run two backend containers against one ChromaDB
volume concurrently.

## Build and start

From the repository root:

```sh
docker compose build backend
docker compose up -d backend
docker compose ps
```

The image startup command is:

```sh
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
```

It uses `PORT` or defaults to `8000`; it does not enable reload, run Alembic,
or run document ingestion. Compose publishes the API only on host loopback so
a host reverse proxy can provide public HTTPS without exposing the container
port directly. Configure the proxy and firewall separately.

## Migrations and operations

Run schema migrations explicitly when deploying a new version. This command
uses the same environment file and image as the backend:

```sh
docker compose run --rm backend alembic upgrade head
```

Inspect logs and health:

```sh
docker compose logs -f backend
docker compose ps
curl http://127.0.0.1:8000/health
```

The container health check considers `/health` healthy only when the response
body reports `status: healthy`; the endpoint's HTTP status remains 200 for
backward compatibility, even when its database check is degraded.

Stop and restart the service without removing persistent data:

```sh
docker compose stop backend
docker compose start backend
```

Or recreate it after an image update:

```sh
docker compose up -d --build backend
```

Do not use `docker compose down -v` unless intentionally deleting the
ChromaDB volume. Ingestion remains a separate manual operation and should not
be run during ordinary startup or deployment.
