# Deploying

The repository builds into one Docker image (API, UI, JDK 21, Maven). In the image, `SANDBOX=local`: Maven runs inside the container, which is the isolation boundary.

## Render (Docker web service)

1. Push the repo to GitHub.
2. Render → **New → Web Service** → connect the repo → Runtime **Docker**.
3. Instance: at least **2 GB RAM**. Maven plus Spring Boot tests do not fit in 512 MB.
4. Environment variables:
   - `APP_API_KEY`: a long random string. **Required on a public URL**: LLM jobs then need it, so visitors can only run the free rules mode.
   - `ANTHROPIC_API_KEY` (or `OPENAI_API_KEY`)
   - `WORKER_THREADS=1`
5. Optional: add a persistent disk mounted at `/data` so job history survives restarts.
6. Health check path: `/api/health`.
7. Metrics: `/metrics` is on by default. Point Grafana Cloud or any Prometheus at it, or set `METRICS_ENABLED=false`.

Render sets `PORT`, which the image's start command respects.

## Railway / Fly.io / any VM

Same image: `docker build -t jakartify . && docker run -p 8000:8000 --env-file .env -v jakartify-data:/data jakartify`.

On a VM you can run the whole stack, including Prometheus and Grafana, with `docker compose up --build -d`. Prometheus and Grafana listen on `127.0.0.1` only; reach them through an SSH tunnel or a reverse proxy with authentication, and set `GRAFANA_ADMIN_PASSWORD`. See [MONITORING.md](MONITORING.md).

## Stricter isolation on your own machine

Run the app on the host (not in Docker) with `SANDBOX=docker`. Each verification then gets a fresh `maven` container whose test phase has no network access. If you run the app itself in a container and mount `/var/run/docker.sock`, set `SANDBOX_HOST_DATA_DIR` to the host path of the data volume so bind mounts resolve.

## Demo tip

For a public demo, leave `rules` available (free, instant) and protect LLM providers with `APP_API_KEY`. Pre-run a few LLM jobs on the samples so reviewers can open finished reports and diffs without waiting.
