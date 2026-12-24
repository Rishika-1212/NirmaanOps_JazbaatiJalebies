# Cloud Run deployment (skeleton)

These manifests describe the target layout. They parse as YAML but **have not been applied to a
real project**; expect to adjust them on the first deploy.

| Compose service | Here | Scaling |
| --- | --- | --- |
| `web` | `web.yaml`, service | 0 to 10 |
| `api` | `api.yaml`, service | 1 to 10 |
| `worker` | `worker.yaml`, worker pool | manual, 1 |
| `beat` | `beat.yaml`, worker pool | manual, exactly 1 |
| `migrate` | `migrate-job.yaml`, job | run once per release |
| `postgres` | Cloud SQL for PostgreSQL 16, private IP | |
| `redis` | Memorystore for Redis 7, private IP | |
| `caddy` | External HTTPS load balancer | |
| `backup` | Cloud SQL automated backups and point-in-time recovery | |
| `media_data` volume | Cloudflare R2 | |

Region: `asia-south1` (Mumbai). Services reach Cloud SQL and Memorystore through Direct VPC egress.

## First-time setup

1. **Database.** Create the instance with a private IP and a database called `nirmaanops`. From a
   machine inside the VPC, run `infra/postgres/bootstrap-roles.sh` as the `postgres` user, with the
   `PG*` and `*_DB_PASSWORD` variables that the `db-bootstrap` service sets in `docker-compose.yml`.
   The script does not need a true superuser, which Cloud SQL does not offer.
2. **Redis.** Set `maxmemory-policy` to `noeviction`; otherwise queued jobs can be dropped.
3. **Secrets.** Create these in Secret Manager: `database-url`, `migration-database-url`,
   `outbox-database-url`, `redis-url`, `jwt-signing-key`, `gemini-api-key`, `r2-access-key-id`,
   `r2-secret-access-key`, `wa-access-token`, `wa-app-secret`, `wa-verify-token`.
4. **Service accounts.** One each for `web`, `api`, `worker`, `beat` and `migrate`. Give each access
   only to the secrets its manifest names, so that only `migrate` can read `migration-database-url`.
5. **Load balancer.** Send `/api/*` and `/ws/*` to `nirmaanops-api` and everything else to
   `nirmaanops-web`. Add the security headers from `infra/caddy/Caddyfile`. Do not route the health
   paths: Cloud Run reserves some URLs that end in `z`, and its probes work without them.

## Each release

```bash
export PROJECT_ID=your-project REGION=asia-south1 DOMAIN=ops.yourdomain.in
export REGISTRY="$REGION-docker.pkg.dev/$PROJECT_ID/nirmaanops" IMAGE_TAG="$(git rev-parse --short HEAD)"
export VPC_NETWORK=your-network VPC_SUBNET=your-subnet API_RUN_URL=https://your-api-service-url
export R2_ENDPOINT=your-endpoint R2_BUCKET=your-bucket
export GEMINI_MODEL=your-model-id WA_PHONE_NUMBER_ID=your-number-id

docker build --build-context contracts=./contracts --target runtime -t "$REGISTRY/backend:$IMAGE_TAG" ./backend
docker build --build-context contracts=./contracts --target runtime -t "$REGISTRY/web:$IMAGE_TAG" \
  --build-arg NEXT_PUBLIC_API_URL="https://$DOMAIN/api/v1" \
  --build-arg NEXT_PUBLIC_WS_URL="wss://$DOMAIN/ws" \
  --build-arg NEXT_PUBLIC_APP_NAME=NirmaanOps ./frontend
docker push "$REGISTRY/backend:$IMAGE_TAG" && docker push "$REGISTRY/web:$IMAGE_TAG"

mkdir -p /tmp/rendered
for file in infra/cloudrun/*.yaml; do envsubst < "$file" > "/tmp/rendered/$(basename "$file")"; done
cd /tmp/rendered

# Migrations first; stop here if they fail.
gcloud run jobs replace migrate-job.yaml --region "$REGION"
gcloud run jobs execute nirmaanops-migrate --region "$REGION" --wait

gcloud run services replace api.yaml --region "$REGION"
gcloud run worker-pools replace worker.yaml --region "$REGION"
gcloud run worker-pools replace beat.yaml --region "$REGION"
gcloud run services replace web.yaml --region "$REGION"
```

## Things to know

- Migrations run while the previous release still serves traffic, so each one must work with the old
  code too: add first, remove in a later release.
- Beat keeps its schedule in `/tmp`. After a restart, a daily job due during the gap is skipped.
- A new WebSocket connection is needed at least every 60 minutes, so clients must reconnect.
- The web service sends all traffic through the VPC because the API accepts internal traffic only.
  Turn on Private Google Access for the subnet.
