# Deploying to Zoho Catalyst

The live site runs on the **Development** environment of the Catalyst project `ideoscribe`, in the IN data centre.

| Part | Where | Address |
|---|---|---|
| Website | Slate app `ideoscribe` | https://ideoscribe.onslate.in |
| API | AppSail `ideoscribeapi` (Docker image) | https://ideoscribeapi-50049378299.development.catalystappsail.in |
| Database | Neon project `ideoscribe` (Singapore, PostgreSQL 18) | settings `DB_*` and `PGSSLMODE=require` |
| Files | Cloudflare R2 | settings `R2_*` |

First run `npm install -g zcatalyst-cli` and `catalyst login`, then run the commands below from this folder.

**Website**: Zoho builds it, using the API address in `frontend/.env.production`.

    catalyst deploy --only slate

**API**: build the image, then upload it. The upload takes about 10 minutes.

    docker build -t ideoscribe-api:latest ../../backend
    catalyst deploy appsail --name ideoscribeapi --source docker://ideoscribe-api:latest --port 8000

The API's settings are kept in the console, under AppSail → ideoscribeapi → Configuration → Environment variables. A change takes effect only after you disable and then enable the AppSail.

Database changes are not applied when the API deploys. Run `alembic upgrade head` against Neon yourself.

**CORS:** Catalyst handles it itself, through Cloud Scale → Authentication → Whitelisting → Authorized Domains. There, `ideoscribe.onslate.in` is entered without `https://` and has CORS turned on. Don't set `CORS_ORIGINS` on the AppSail: the API would then send a second copy of the header, and browsers would refuse the reply.

**Limits:**
- A request is cut off after about 30–40 seconds.
- An idle instance is stopped after about 5 minutes. A cron job calls `/health` every 2 minutes to keep it running.
- The Docker code sandbox cannot run on AppSail.
