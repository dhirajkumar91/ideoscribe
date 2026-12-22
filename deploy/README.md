# Live site

One server runs everything with Docker:

| Service | Job |
|---|---|
| `web` | Caddy: HTTPS, the React website, and `/api` passed on to the API |
| `api` | FastAPI (one worker) |
| `migrate` | Updates the database tables at each start, then stops |
| `db` | PostgreSQL with pgvector; not reachable from the internet |

PDFs and figures are in Cloudflare R2 (`STORAGE_MODE=r2` is fixed in `compose.yaml`).

## Start

Run all commands in this folder.

```bash
cp .env.example .env            # then fill in the values
docker compose up -d --build
docker compose ps               # "api" and "web" should be running
docker compose logs -f api
```

With the default settings the site opens at `http://localhost:8080`.

On the server, set `SITE_ADDRESS` to the domain name and the ports to 80 and 443. The domain must already point to the server. If its DNS is at Cloudflare, use "DNS only" (grey cloud): with the proxy on, all visitors would seem to have the same address and share one search limit.

## Bring an existing database

Do this **before the first full start**, while the new database is empty:

```bash
docker compose up -d db
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error' < ideoscribe.dump
docker compose up -d --build
```

For a new, empty library, create the first admin instead:

```bash
docker compose exec api python scripts/create_admin.py --email you@example.com
```

## Update, back up, stop

```bash
git pull && docker compose up -d --build
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > backup.dump
docker compose down             # keeps all data
```

`docker compose down -v` **deletes the database**. Do not use it on the server.
