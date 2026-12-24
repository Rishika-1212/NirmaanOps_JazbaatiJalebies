# NirmaanOps

Voice-first operations for multi-site construction contractors, in Marathi, Hindi and English.

## Run it

You need Docker with Compose v2, plus `openssl` and `curl`. On Windows, use WSL or Git Bash.

```bash
cp .env.example .env && ./deploy.sh
make seed-demo      # optional: fictional demo company
```

Open http://localhost. No external accounts are needed: AI runs in replay mode and WhatsApp in
simulator mode. If port 80 is taken, change `HTTP_PORT` in `.env`, and add the same port to
`CORS_ORIGINS`, `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_WS_URL`.

`deploy.sh` generates the blank secrets in `.env`. After that, `docker compose up --build -d` works
on its own too.

## Work on it

| Command | What it does |
| --- | --- |
| `make dev` | Start with hot reload |
| `make test` | All backend tests; `make safety` and `make scenarios` run subsets |
| `make lint` | Ruff, mypy, ESLint and TypeScript |
| `make migration MSG="add x"` | Draft a migration from changes in `models.py` |
| `make backup` | Back up the database now |
| `make check-contributors` | List contributors and check commit attribution |

## Where things go

| Path | Contents |
| --- | --- |
| `backend/app/main.py` | API entry point; add feature routers under `/api/v1` and `/ws` |
| `backend/app/worker.py` | Celery app; list feature task modules in `include` |
| `backend/app/infrastructure/db/` | Models and tenant-safe sessions |
| `frontend/` | Next.js 15 app; `app/page.tsx` is a status page to replace |
| `contracts/` | Design tokens, skills and industry templates shared by both |
| `infra/` | Caddy, PostgreSQL scripts and Cloud Run manifests |
| `docs/` | Architecture and decisions |

Start with [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Go to production

Set `APP_ENV=production` and a real domain in `SITE_ADDRESS`, then fill in the Gemini and WhatsApp
credentials. `./deploy.sh --check` lists whatever is still missing or unsafe. Scheduled backups
cover the database only and stay on the same machine: copy them elsewhere, along with the
`media_data` volume. For Google Cloud, see [infra/cloudrun](infra/cloudrun/README.md).
