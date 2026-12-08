# Dynatrace microservice log-analysis lab

A parcel-tracking incident exercise for Docker Compose. Requests follow **tracking API → tracking service → carrier adapter**. The API stays reachable across all phases. Learners use service logs to investigate why some parcels keep showing an old status.

## Run the lab

Use Docker Desktop or Docker Engine with the Docker Compose CLI plugin. Run the commands from the repository root with `docker compose` (two words). The file uses the Compose Specification, including the top-level `name` and service profiles. Python 3.12 on the host is needed only for optional log upload.

```bash
docker compose version
docker compose -f docker-compose.yml --profile exercise --profile continuous config --quiet
docker compose up --build --wait
docker compose run --rm traffic
docker compose logs --no-color --no-log-prefix carrier-adapter tracking-service tracking-api
```

If validation fails, check that you are running the Compose plugin and using the original `docker-compose.yml` from the repository. Remove `--quiet` to also see the resolved configuration after a successful validation.

The traffic command prints a fresh `run_id` and a response summary. It sends 48 HTTP requests through baseline, incident, and recovery. The JSON events have UTC timestamps arranged across three simulated five-minute windows, and each request ID is shared by the three services.

The public-facing lab service binds to loopback. Its health endpoint is `http://127.0.0.1:8080/health`. Run `docker compose down` after the exercise.

## Run with legacy `docker-compose`

If your machine uses the older standalone command, use `docker-compose.legacy.yml`. It uses Compose file format 2.4 and selects traffic services by name. Run these commands from the repository root.

```bash
docker-compose --version
docker-compose -f docker-compose.legacy.yml config -q
docker-compose -f docker-compose.legacy.yml up -d --build tracking-api
curl -fsS http://localhost:8080/health
docker-compose -f docker-compose.legacy.yml run --rm traffic
```

The health check can take a few seconds after `up`. Retry it until it returns HTTP 200. The one-off traffic run prints a `run_id` for the [log-analysis exercise](LAB.md). To read the service logs, use the same file. For the optional uploader, export raw logs with the second command from Bash:

```bash
docker-compose -f docker-compose.legacy.yml logs --no-color tracking-api tracking-service carrier-adapter
for service in tracking-api tracking-service carrier-adapter; do
  docker logs "$(docker-compose -f docker-compose.legacy.yml ps -q "$service")"
done > lab-logs.jsonl
```

For the [recurring incident exercise](ALERTS.md), start the continuous traffic service explicitly:

```bash
docker-compose -f docker-compose.legacy.yml up -d --build continuous-traffic
docker-compose -f docker-compose.legacy.yml logs -f continuous-traffic
```

Stop the lab with `docker-compose -f docker-compose.legacy.yml down`. Specify a service with `up` so only the selected traffic mode starts.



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

## Run recurring incidents

```bash
docker compose --profile continuous up --build --wait
docker compose logs -f continuous-traffic tracking-api
```

The service generates one request at a time, cycling through baseline, a stale-data incident, carrier latency, carrier outage, and recovery. By default it pauses two seconds between requests and sends 12 requests in each phase. Use `TRAFFIC_INTERVAL_SECONDS`, `TRAFFIC_REQUESTS_PER_PHASE`, or `TRAFFIC_ROUNDS` to change the load. The default of zero rounds runs until stopped. Use `docker compose --profile continuous down` to stop the stack.

Logs include `TRACE`, `DEBUG`, `INFO`, `WARN`, `ERROR`, and `FATAL`, plus request IDs, trace IDs, span IDs, and durations. The simulated `FATAL` event means the carrier circuit is open. The service remains available for other traffic. See [alert scenarios and DQL](ALERTS.md).

### Produce separate Dynatrace outage problems

For the Parcel Issue Tracker exercise, leave enough quiet time after recovery for the previous problem to close. The hosted tracker lab uses a seven-minute cooldown after each round. The standalone log-analysis lab defaults to zero. To use the hosted cadence on your own system, add `TRAFFIC_RECOVERY_SECONDS=420` to your Compose `.env` file before starting continuous traffic. This works with both Compose files.

The generator emits a `state: cooldown` log between rounds. A single run with `TRAFFIC_ROUNDS=1` exits immediately after completing the recovery phase.

## View distributed traces

The services propagate W3C trace context. The bundled OpenTelemetry Collector receives OTLP/HTTP and prints spans:

```bash
docker compose logs -f otel-collector
```

For Dynatrace, set these environment variables **before** starting Compose:

| Variable | Value |
|---|---|
| `LAB_OTLP_TRACES_ENDPOINT` | `https://YOUR_ENVIRONMENT_ID.live.dynatrace.com/api/v2/otlp/v1/traces` |
| `LAB_OTLP_TRACES_HEADERS` | `Authorization=Api-Token%20YOUR_TOKEN` for a Classic token with `openTelemetryTrace.ingest`, or `Authorization=Bearer%20YOUR_TOKEN` for a platform token with `openpipeline:traces:ingest` |

Percent-encode the header value if needed. These settings route traces directly to Dynatrace instead of the local Collector. JSON logs still go to stdout. Use the optional uploader above to send a selected run's logs. Keep tokens in your shell environment. [Dynatrace OTLP trace ingest API](https://docs.dynatrace.com/docs/dynatrace-api/environment-api/opentelemetry/post-traces)
