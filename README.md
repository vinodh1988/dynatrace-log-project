# Dynatrace microservice log-analysis lab

A checkout incident exercise for Docker Compose. Requests follow **gateway → checkout → payments**. The payments service simulates an authorization provider timeout during an incident window. The lab runs independently of AWS and databases.

## Run the lab

Requirements are Docker Engine or Docker Desktop with Compose v2. Python 3.12 on the host is needed only for optional log upload.

```bash
docker compose up --build --wait
docker compose run --rm traffic
docker compose logs --no-color --no-log-prefix payments checkout gateway
```

The traffic command prints a fresh `run_id` and a status summary. It sends 48 HTTP requests through three phases in seconds. The JSON events carry recent UTC timestamps arranged across three simulated five-minute windows. Requests carry the same ID across services.

The gateway health endpoint is available at `http://127.0.0.1:8080/health`. Checkout and payments are reachable on the Compose network. Run `docker compose down` after the exercise.

## Send a run to Dynatrace (optional)

1. Export the logs from the three services.

   ```bash
   docker compose logs --no-color --no-log-prefix payments checkout gateway > lab-logs.jsonl
   ```

   On Windows PowerShell, use `docker compose logs --no-color --no-log-prefix payments checkout gateway | Set-Content -Encoding utf8 lab-logs.jsonl`.

2. Check the records selected for your `run_id`.

   ```bash
   python ingest.py lab-logs.jsonl --run-id YOUR_RUN_ID --dry-run
   ```

3. Set `DT_ENVIRONMENT_ID` to your SaaS environment ID and `DT_LOG_INGEST_TOKEN` in your shell to a Classic access token with `logs.ingest`. For a platform token with `openpipeline:logs:ingest`, also set `DT_TOKEN_SCHEME=Bearer`. Credentials are read from the environment. [Dynatrace Logs Ingest API](https://docs.dynatrace.com/docs/dynatrace-api/environment-api/log-monitoring-v2/post-ingest-logs)

   ```bash
   python ingest.py lab-logs.jsonl --run-id YOUR_RUN_ID
   ```

4. Open Dynatrace **Logs** and follow [the exercise](LAB.md). Upload a run once to avoid duplicate log counts. Generate a fresh run if its event timestamps have aged out of the exercise's 30-minute search window.
