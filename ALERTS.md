# Recurring alert scenarios

Start the continuous traffic service and select a completed round by its `run_id`. Each round sends one request at a time through five phases. The default is 12 requests per phase with a two-second pause after each request. Every third request uses Northline.

| Phase | User impact | Signal to investigate |
|---|---|---|
| Baseline | Tracking statuses are fresh | A baseline for normal latency and error rates |
| Carrier schema change (`incident`) | Four requests return stale parcel status with HTTP 200 | Tracking API freshness changes and `UNKNOWN_CARRIER_STATUS` appears in the adapter |
| Carrier latency (`carrier_latency`) | Four requests take at least 350 ms and still return fresh statuses | Tracking API latency and `CARRIER_RESPONSE_SLOW` |
| Carrier outage (`carrier_outage`) | Four requests return HTTP 503 | Tracking API failures and `FATAL` circuit-open events in the adapter |
| Recovery | Tracking statuses are fresh again | The three incident signals disappear |

## Measure the signals

After uploading the round’s log records, replace `YOUR_RUN_ID` in Dynatrace Logs or Notebooks:

```dql
fetch logs, from: -30m
| filter lab == "parcel-tracking-lab" and run_id == "YOUR_RUN_ID"
| filter service == "tracking-api" and (event == "tracking_response" or event == "tracking_unavailable")
| summarize responses = count(),
    stale = countIf(freshness == "stale"),
    unavailable = countIf(toLong(status) == 503),
    slow = countIf(toDouble(duration_ms) >= 300),
    by: {window = bin(timestamp, 1m), phase}
| sort window asc
```

Start with three thresholds for the exercise: any stale response, any HTTP 503, or any response of at least 300 ms in a one-minute window. Compare the three signals separately. Alerting on HTTP status alone misses stale data and slow but successful responses.

## Correlate the logs with a distributed trace

Find one affected tracking API log and copy its `trace_id`. Filter the logs by that ID, then open Distributed Tracing for the same time range and look up the ID. Alternatively, search the Collector output for the ID in a local run. Expect one traffic span and three backend spans. The carrier-latency scenario shows the injected delay in the carrier-adapter span.

The scenarios generate observable signals. They do not create alert rules in your Dynatrace account.
