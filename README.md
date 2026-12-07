# Dynatrace microservice log-analysis lab

A parcel-tracking incident exercise for Docker Compose. Requests follow **tracking API → tracking service → carrier adapter**. The API stays reachable across all phases. Learners use service logs to investigate why some parcels keep showing an old status.

## Run the lab

Requirements are Docker Engine or Docker Desktop with Compose v2. Python 3.12 on the host is needed only for optional log upload.

```bash
docker compose up --build --wait
docker compose run --rm traffic
docker compose logs --no-color --no-log-prefix carrier-adapter tracking-service tracking-api
```

The traffic command prints a fresh `run_id` and a response summary. It sends 48 HTTP requests through baseline, incident, and recovery. The JSON events have UTC timestamps arranged across three simulated five-minute windows, and each request ID is shared by the three services.

The public-facing lab service binds to loopback. Its health endpoint is `http://127.0.0.1:8080/health`. Run `docker compose down` after the exercise.

## Send a run to Dynatrace (optional)

1. Export the logs from the three services.

   ```bash
   docker compose logs --no-color --no-log-prefix carrier-adapter tracking-service tracking-api > lab-logs.jsonl
   ```

   On PowerShell, pipe the same command to `Set-Content -Encoding utf8 lab-logs.jsonl`.

2. Check the records selected for your `run_id`.

   ```bash
   python ingest.py lab-logs.jsonl --run-id YOUR_RUN_ID --dry-run
   ```

3. Set `DT_ENVIRONMENT_ID` to your SaaS environment ID and `DT_LOG_INGEST_TOKEN` to a Classic access token with `logs.ingest`. For a platform token with `openpipeline:logs:ingest`, also set `DT_TOKEN_SCHEME=Bearer`. [Dynatrace Logs Ingest API](https://docs.dynatrace.com/docs/dynatrace-api/environment-api/log-monitoring-v2/post-ingest-logs)

   ```bash
   python ingest.py lab-logs.jsonl --run-id YOUR_RUN_ID
   ```

4. Open Dynatrace **Logs** and follow [the exercise](LAB.md). Upload a run once to avoid duplicate counts. Replay the traffic if the data has aged out of the 30-minute search window.
