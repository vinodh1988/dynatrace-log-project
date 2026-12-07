# Exercise · Follow a checkout failure

**Time:** 20 minutes

A spike in checkout failures was reported. Use the logs to locate the spike, identify which service generated the first error, and determine what the gateway returned.

## 1. Find the incident window

After exporting and ingesting a run, replace `YOUR_RUN_ID` with the identifier printed by the traffic command. Count the observable checkout failures at the gateway once per request.

```dql
fetch logs, from: -30m
| filter lab == "checkout-timeout-lab" and run_id == "YOUR_RUN_ID"
| filter service == "gateway" and contains(content, "error_code=PAYMENT_TIMEOUT")
| summarize failures = count(), by: { window = bin(timestamp, 5m) }
| sort window asc
```

## 2. Trace one request

Find a failed gateway entry and copy its `request_id`. Then look for the same ID in all three services.

```dql
fetch logs, from: -30m
| filter lab == "checkout-timeout-lab" and run_id == "YOUR_RUN_ID"
| filter request_id == "YOUR_REQUEST_ID"
| fields timestamp, service, phase, event, loglevel, content
| sort timestamp asc
```

## 3. Compare competing patterns

Count error codes by service and phase. Explain whether optional cache misses track the failures.

```dql
fetch logs, from: -30m
| filter lab == "checkout-timeout-lab" and run_id == "YOUR_RUN_ID"
| filter isNotNull(error_code)
| summarize entries = count(), by: { phase, service, error_code }
| sort entries desc
```

## 4. Report your finding

Write three lines identifying the incident window, the first failing service, and the client-facing status. Cite one request ID.

**Instructor check.** There are 12 successful baseline requests, 16 successes and 8 failures during the incident, and 12 successful recovery requests. Each failed request starts with a payments `provider_timeout` (504), then checkout records `payment_failed` (504), and the gateway returns 503. Optional cache warnings occur independently. Counting all timeout log entries gives 24 because each failed request generates three, so use the gateway view for impact.
