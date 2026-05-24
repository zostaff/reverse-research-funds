# deploy/

Container + Kubernetes manifests for the monitoring loop.

## Build the image

```bash
docker build -t reverse-quant:dev -f deploy/Dockerfile .
```

Multi-stage Python 3.12 slim. Non-root runtime user (`uid=10001`). Final
image is under 200 MB.

## Run locally

```bash
docker run --rm \
  -e ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY \
  -e EDGAR_USER_AGENT="Your Name your@email.com" \
  -v $(pwd)/config.yaml:/app/config.yaml:ro \
  -p 8080:8080 \
  reverse-quant:dev \
  --config /app/config.yaml --scheduler --serve --serve-host 0.0.0.0
```

`/health`, `/metrics`, `/events`, `/alerts/{id}` will be on
`http://localhost:8080`. The scheduler fires `run_once` every
`interval_seconds` (default 600).

## Kubernetes

`k8s-cronjob.yaml` contains:

1. **CronJob** — fires `run_monitor.py --once` every 10 minutes.
   `concurrencyPolicy: Forbid` prevents overlap; `activeDeadlineSeconds: 540`
   kills cycles that run too long.
2. **Deployment + Service** — long-lived ops surface (`/metrics`, `/health`,
   `/events`, `/alerts/{id}`). Single replica because the local SQLite is
   single-writer; with Postgres you can scale horizontally.
3. **ServiceMonitor** — Prometheus Operator integration. Drop the resource
   if you don't run the operator.

Required Secrets / ConfigMaps:

```bash
kubectl create secret generic reverse-quant-secrets \
  --from-literal=anthropic_api_key=sk-ant-... \
  --from-literal=slack_webhook_url=https://hooks.slack.com/... \
  --from-literal=sendgrid_api_key=SG....

kubectl create configmap reverse-quant-config \
  --from-file=config.yaml=./config.yaml \
  --from-literal=edgar_user_agent="Your Org ops@example.com"
```

And a PVC if you stay on SQLite:

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: reverse-quant-data
spec:
  accessModes: ["ReadWriteOnce"]
  resources:
    requests:
      storage: 5Gi
```

Switching to managed Postgres: set `db_url: postgresql+psycopg://...` in
config.yaml, drop the PVC, and bump the Deployment replicas to taste.

## Migration paths

| from | to | how |
|---|---|---|
| SQLite | Postgres | swap `db_url` in config; remove PVC; replicas > 1 OK |
| CronJob + Deployment | single long-lived pod | run with `--scheduler --serve` only |
| Prometheus Operator | plain scrape config | drop the `ServiceMonitor` and add a `scrape_configs` job |
| in-cluster image registry | external | replace `image: ghcr.io/zostaff/...` |
