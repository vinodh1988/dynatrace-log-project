"""Parcel tracking microservices and deterministic incident replay."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

from lab import LAB


TRACER = trace.get_tracer(__name__)
PHASES = (("baseline", 12), ("incident", 24), ("recovery", 12))
CONTINUOUS_PHASES = ("baseline", "incident", "carrier_latency", "carrier_outage", "recovery")
SERVICE_OFFSETS = {"carrier-adapter": 0, "tracking-service": 30, "tracking-api": 60}
HEADERS = ("X-Lab-Time", "X-Lab-Phase", "X-Lab-Run", "X-Request-Id", "X-Lab-Index")


def utc_text(timestamp):
    return timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def request(url, headers):
    headers = dict(headers)
    propagate.inject(headers)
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
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        entry.update(trace_id=f"{context.trace_id:032x}", span_id=f"{context.span_id:016x}")
    entry["content"] = " ".join(
        f"{field}={entry[field]}"
        for field in ("service", "event", "request_id", "phase", "status", "freshness",
                      "carrier", "carrier_code", "error_code", "duration_ms", "trace_id")
        if field in entry
    )
    print(json.dumps(entry, separators=(",", ":")), flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def emit(self, role, headers, event, status, **details):
        log(role, headers, event, status, duration_ms=round((time.monotonic() - self.started_at) * 1000, 2),
            **details)

    def send_result(self, status, **fields):
        span = trace.get_current_span()
        span.set_attribute("http.response.status_code", status)
        if status >= 500:
            span.set_status(Status(StatusCode.ERROR))
        if "freshness" in fields:
            span.set_attribute("lab.freshness", fields["freshness"])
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
        if not all(headers.values()) or headers["X-Lab-Phase"] not in CONTINUOUS_PHASES:
            return self.send_result(400)
        try:
            index = int(headers["X-Lab-Index"])
            timestamp = parse_time(headers["X-Lab-Time"])
            if timestamp.utcoffset() != timedelta(0):
                return self.send_result(400)
        except ValueError:
            return self.send_result(400)

        attributes = {
            "http.request.method": "POST", "http.route": path,
            "lab.scenario": headers["X-Lab-Phase"], "lab.run_id": headers["X-Lab-Run"],
            "lab.request_id": headers["X-Request-Id"],
        }
        self.started_at = time.monotonic()
        with TRACER.start_as_current_span(
            f"POST {path}", context=propagate.extract(self.headers),
            kind=SpanKind.SERVER, attributes=attributes
        ):
            self.handle_tracking(role, headers, index)

    def handle_tracking(self, role, headers, index):
        carrier = "northline" if index % 3 == 0 else "coastpost"
        phase = headers["X-Lab-Phase"]
        trace.get_current_span().set_attribute("lab.carrier", carrier)
        if role == "tracking-api" and index % 4 == 0:
            self.emit(role, headers, "request_received", 0, loglevel="TRACE", carrier=carrier)
        if role == "tracking-service" and index % 5 == 0:
            self.emit(role, headers, "carrier_selected", 0, loglevel="DEBUG", carrier=carrier)
        if role == "carrier-adapter":
            if carrier == "northline" and phase == "carrier_outage":
                self.emit(role, headers, "carrier_circuit_open", 503, carrier=carrier,
                          loglevel="FATAL", error_code="CARRIER_UNAVAILABLE")
                return self.send_result(503)
            if carrier == "northline" and phase == "carrier_latency":
                time.sleep(0.35)
                self.emit(role, headers, "carrier_response_slow", 200, carrier=carrier,
                          loglevel="WARN", error_code="CARRIER_RESPONSE_SLOW")
            if carrier == "northline" and headers["X-Lab-Phase"] == "incident":
                self.emit(role, headers, "status_mapping_failed", 422, carrier=carrier,
                    carrier_code="AT_DEPOT_V2", loglevel="ERROR", error_code="UNKNOWN_CARRIER_STATUS")
                return self.send_result(422)
            self.emit(role, headers, "status_mapped", 200, carrier=carrier, carrier_code="IN_TRANSIT")
            return self.send_result(200, parcel_status="in_transit", freshness="fresh")

        status, body = request(self.server.upstream, headers)
        if role == "tracking-service":
            if index % 11 == 0:
                self.emit(role, headers, "optional_location_missing", status, loglevel="WARN",
                    error_code="LOCATION_METADATA_MISSING")
            if status == 422:
                self.emit(role, headers, "cached_status_used", 200, carrier=carrier, freshness="stale",
                    loglevel="WARN", error_code="STALE_STATUS_FALLBACK")
                return self.send_result(200, parcel_status="label_created", freshness="stale")
        if status == 200:
            freshness = body["freshness"]
            event = "tracking_response" if role == "tracking-api" else "status_refreshed"
            self.emit(role, headers, event, 200, carrier=carrier, freshness=freshness)
            return self.send_result(200, **body)

        status = 503 if status == 503 else 502
        error = "CARRIER_UNAVAILABLE" if status == 503 else "UPSTREAM_UNAVAILABLE"
        self.emit(role, headers, "tracking_unavailable", status, carrier=carrier, loglevel="ERROR",
                  error_code=error)
        return self.send_result(status)


def serve(role):
    upstreams = {
        "tracking-api": "http://tracking-service:8080/track",
        "tracking-service": "http://carrier-adapter:8080/carrier-status",
    }
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Handler)
    server.role = role
    server.upstream = os.getenv("UPSTREAM_URL", upstreams.get(role, ""))
    server.serve_forever()


def send_tracking_request(run_id, phase, index, timestamp):
    headers = {
        "X-Lab-Time": utc_text(timestamp),
        "X-Lab-Phase": phase,
        "X-Lab-Run": run_id,
        "X-Request-Id": f"{run_id}-{phase}-{index:02d}",
        "X-Lab-Index": str(index),
    }
    url = os.getenv("TRACKING_URL", "http://tracking-api:8080/track")
    with TRACER.start_as_current_span(
        "tracking request", kind=SpanKind.CLIENT,
        attributes={"lab.scenario": phase, "lab.run_id": run_id,
                    "lab.request_id": headers["X-Request-Id"]}
    ) as span:
        status, body = request(url, headers)
        span.set_attribute("http.response.status_code", status)
        if status >= 500:
            span.set_status(Status(StatusCode.ERROR))
        return f"{status}_{body.get('freshness', 'unknown')}"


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
            counts[send_tracking_request(run_id, phase, i, stamp)] += 1
        results[phase] = dict(counts)
    print(json.dumps({"run_id": run_id, "traffic_results": results}), flush=True)
    expected = {
        "baseline": {"200_fresh": 12},
        "incident": {"200_fresh": 16, "200_stale": 8},
        "recovery": {"200_fresh": 12},
    }
    return 0 if results == expected else 1


def continuously_generate(rounds, requests_per_phase, interval, recovery_seconds=0):
    completed = 0
    while rounds == 0 or completed < rounds:
        run_id = uuid4().hex[:12]
        print(json.dumps({"run_id": run_id, "state": "started"}), flush=True)
        for phase in CONTINUOUS_PHASES:
            counts = Counter()
            for i in range(1, requests_per_phase + 1):
                counts[send_tracking_request(run_id, phase, i, datetime.now(timezone.utc))] += 1
                time.sleep(interval)
            print(json.dumps({"run_id": run_id, "phase": phase, "traffic_results": dict(counts)}), flush=True)
        completed += 1
        if recovery_seconds and (rounds == 0 or completed < rounds):
            print(json.dumps({"run_id": run_id, "state": "cooldown",
                              "recovery_seconds": recovery_seconds}), flush=True)
            time.sleep(recovery_seconds)
    return 0


def configure_tracing(role):
    provider = TracerProvider(resource=Resource.create({"service.name": role, "service.namespace": LAB}))
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    if endpoint:
        exporter = OTLPSpanExporter(endpoint=endpoint, timeout=3)
        provider.add_span_processor(BatchSpanProcessor(exporter, max_queue_size=512,
                                                       max_export_batch_size=64, schedule_delay_millis=500))
    trace.set_tracer_provider(provider)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=(*SERVICE_OFFSETS, "traffic", "continuous-traffic"))
    args = parser.parse_args()
    role = args.role
    if role == "continuous-traffic":
        try:
            rounds = int(os.getenv("TRAFFIC_ROUNDS", "0"))
            requests = int(os.getenv("TRAFFIC_REQUESTS_PER_PHASE", "12"))
            interval = float(os.getenv("TRAFFIC_INTERVAL_SECONDS", "2"))
            recovery = int(os.getenv("TRAFFIC_RECOVERY_SECONDS", "0"))
        except ValueError:
            parser.error("Traffic settings must be numeric.")
        if rounds < 0 or not 6 <= requests <= 20 or not 0.2 <= interval <= 60:
            parser.error("Use TRAFFIC_ROUNDS >= 0, 6–20 requests per phase, and a 0.2–60 second interval.")
        if not 0 <= recovery <= 3600:
            parser.error("Use TRAFFIC_RECOVERY_SECONDS between 0 and 3600.")
        configure_tracing(role)
        return continuously_generate(rounds, requests, interval, recovery)
    configure_tracing(role)
    if role == "traffic":
        return replay()
    serve(role)
    return 0


if __name__ == "__main__":
    sys.exit(main())
