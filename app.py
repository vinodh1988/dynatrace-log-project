"""Parcel tracking microservices and deterministic incident replay."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


LAB = "parcel-tracking-lab"
PHASES = (("baseline", 12), ("incident", 24), ("recovery", 12))
SERVICE_OFFSETS = {"carrier-adapter": 0, "tracking-service": 30, "tracking-api": 60}
HEADERS = ("X-Lab-Time", "X-Lab-Phase", "X-Lab-Run", "X-Request-Id", "X-Lab-Index")


def utc_text(timestamp):
    return timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def request(url, headers):
    try:
        with urlopen(Request(url, headers=headers, method="POST"), timeout=3) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        error.close()
        return error.code, {}
    except (OSError, ValueError):
        return 502, {}


def log(role, headers, event, status, **details):
    event_time = parse_time(headers["X-Lab-Time"]) + timedelta(milliseconds=SERVICE_OFFSETS[role])
    entry = {
        "lab": LAB,
        "timestamp": utc_text(event_time),
        "loglevel": details.pop("loglevel", "INFO"),
        "service": role,
        "phase": headers["X-Lab-Phase"],
        "run_id": headers["X-Lab-Run"],
        "request_id": headers["X-Request-Id"],
        "route": "/track",
        "event": event,
        "status": status,
        **details,
    }
    entry["content"] = " ".join(
        f"{field}={entry[field]}"
        for field in ("service", "event", "request_id", "phase", "status", "freshness",
                      "carrier", "carrier_code", "error_code")
        if field in entry
    )
    print(json.dumps(entry, separators=(",", ":")), flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send_result(self, status, **fields):
        body = json.dumps(fields).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_result(200 if self.path == "/health" else 404)

    def do_POST(self):
        role = self.server.role
        path = "/carrier-status" if role == "carrier-adapter" else "/track"
        if self.path != path:
            return self.send_result(404)
        headers = {field: self.headers.get(field) for field in HEADERS}
        if not all(headers.values()) or headers["X-Lab-Phase"] not in dict(PHASES):
            return self.send_result(400)
        try:
            index = int(headers["X-Lab-Index"])
            timestamp = parse_time(headers["X-Lab-Time"])
            if timestamp.utcoffset() != timedelta(0):
                return self.send_result(400)
        except ValueError:
            return self.send_result(400)

        carrier = "northline" if index % 3 == 0 else "coastpost"
        if role == "carrier-adapter":
            if carrier == "northline" and headers["X-Lab-Phase"] == "incident":
                log(role, headers, "status_mapping_failed", 422, carrier=carrier,
                    carrier_code="AT_DEPOT_V2", loglevel="ERROR", error_code="UNKNOWN_CARRIER_STATUS")
                return self.send_result(422)
            log(role, headers, "status_mapped", 200, carrier=carrier, carrier_code="IN_TRANSIT")
            return self.send_result(200, parcel_status="in_transit", freshness="fresh")

        status, body = request(self.server.upstream, headers)
        if role == "tracking-service":
            if index % 11 == 0:
                log(role, headers, "optional_location_missing", status, loglevel="WARN",
                    error_code="LOCATION_METADATA_MISSING")
            if status == 422:
                log(role, headers, "cached_status_used", 200, carrier=carrier, freshness="stale",
                    loglevel="WARN", error_code="STALE_STATUS_FALLBACK")
                return self.send_result(200, parcel_status="label_created", freshness="stale")
        if status == 200:
            freshness = body["freshness"]
            event = "tracking_response" if role == "tracking-api" else "status_refreshed"
            log(role, headers, event, 200, carrier=carrier, freshness=freshness)
            return self.send_result(200, **body)

        log(role, headers, "upstream_unavailable", 502, carrier=carrier, loglevel="ERROR",
            error_code="UPSTREAM_UNAVAILABLE")
        return self.send_result(502)


def serve(role):
    upstreams = {
        "tracking-api": "http://tracking-service:8080/track",
        "tracking-service": "http://carrier-adapter:8080/carrier-status",
    }
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Handler)
    server.role = role
    server.upstream = os.getenv("UPSTREAM_URL", upstreams.get(role, ""))
    server.serve_forever()


def replay():
    run_id = uuid4().hex[:12]
    now = datetime.now(timezone.utc)
    boundary = now.replace(minute=(now.minute // 5) * 5, second=0, microsecond=0)
    start = boundary - timedelta(minutes=15)
    results = {}
    for phase_number, (phase, total) in enumerate(PHASES):
        counts = Counter()
        for i in range(1, total + 1):
            stamp = start + timedelta(minutes=5 * phase_number, seconds=i * 10)
            headers = {
                "X-Lab-Time": utc_text(stamp),
                "X-Lab-Phase": phase,
                "X-Lab-Run": run_id,
                "X-Request-Id": f"{run_id}-{phase}-{i:02d}",
                "X-Lab-Index": str(i),
            }
            status, body = request(os.getenv("TRACKING_URL", "http://tracking-api:8080/track"), headers)
            counts[f"{status}_{body.get('freshness', 'unknown')}"] += 1
        results[phase] = dict(counts)
    print(json.dumps({"run_id": run_id, "traffic_results": results}), flush=True)
    expected = {
        "baseline": {"200_fresh": 12},
        "incident": {"200_fresh": 16, "200_stale": 8},
        "recovery": {"200_fresh": 12},
    }
    return 0 if results == expected else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=(*SERVICE_OFFSETS, "traffic"))
    role = parser.parse_args().role
    if role == "traffic":
        return replay()
    serve(role)
    return 0


if __name__ == "__main__":
    sys.exit(main())
