# Exercise · Why did the parcel stop moving?

**Time:** 20 minutes

Customers report that parcel tracking shows an outdated status. The API health check passes. Use the logs to determine which carrier was affected and whether the problem stopped after recovery.

## 1. Measure the user-visible impact

Replace `YOUR_RUN_ID` with the identifier printed by the traffic command. Count fresh and stale responses across the three windows.

```dql
fetch logs, from: -30m
| filter lab == "parcel-tracking-lab" and run_id == "YOUR_RUN_ID"
| filter service == "tracking-api" and event == "tracking_response"
| summarize responses = count(), by: { phase, carrier, freshness }
| sort phase, carrier, freshness
```

## 2. Follow one stale response across services

Find a tracking API log with `freshness == "stale"` and copy its `request_id`.

```dql
fetch logs, from: -30m
| filter lab == "parcel-tracking-lab" and run_id == "YOUR_RUN_ID"
| filter request_id == "YOUR_REQUEST_ID"
| fields timestamp, service, phase, event, loglevel, content
| sort timestamp asc
```

## 3. Compare recurring patterns

Group by carrier status code and error code. Check which patterns appear during baseline or recovery as well.

```dql
fetch logs, from: -30m
| filter lab == "parcel-tracking-lab" and run_id == "YOUR_RUN_ID"
| filter isNotNull(error_code)
| summarize entries = count(), by: { phase, service, carrier_code, error_code }
| sort entries desc
```

## 4. Explain the incident

Write three lines with the affected carrier, the count of stale responses, and the reason clients still saw HTTP 200. Include one request ID as evidence.

**Instructor check.** All 48 API responses are HTTP 200. Eight Northline requests in the incident window carry stale data: the adapter rejects the new `AT_DEPOT_V2` carrier status, the tracking service returns a cached parcel status, and the API returns that stale status successfully. Optional location warnings occur independently. All baseline and recovery responses are fresh.
