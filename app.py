"""HTTP microservices and traffic replay for the checkout log-analysis lab."""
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


LAB = "checkout-timeout-lab"
PHASES = (("baseline", 12), ("incident", 24), ("recovery", 12))


def utc_text(timestamp):
    return timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def request(url, headers):
    try:
        with urlopen(Request(url, headers=headers, method="POST"), timeout=3) as response:
            return response.status
    except HTTPError as error:
        error.close()
        return error.code
    except OSError:
        return 502


def log(service, headers, event, status, level="INFO", error_code=None):
    offset_ms = {"payments": 0, "checkout": 30, "gateway": 60}[service]
    event_time = datetime.fromisoformat(headers["X-Lab-Time"].replace("Z", "+00:00")) + timedelta(milliseconds=offset_ms)
    entry = {
        "lab": LAB,
        "timestamp": utc_text(event_time),
        "loglevel": level,
        "service": service,
        "phase": headers["X-Lab-Phase"],
        "run_id": headers["X-Lab-Run"],
        "request_id": headers["X-Request-Id"],
        "route": "/checkout",
        "event": event,
        "status": status,
    }
    if error_code:
        entry["error_code"] = error_code
    entry["content"] = " ".join(
        f"{field}={entry[field]}"
        for field in ("service", "event", "request_id", "phase", "status", "error_code")
        if field in entry
    )
    print(json.dumps(entry, separators=(",", ":")), flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send_result(self, status):
        body = json.dumps({"status": status}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_result(200 if self.path == "/health" else 404)

    def do_POST(self):
        role = self.server.role
        if self.path != ("/authorize" if role == "payments" else "/checkout"):
            return self.send_result(404)
        fields = ("X-Lab-Time", "X-Lab-Phase", "X-Lab-Run", "X-Request-Id", "X-Lab-Index")
        headers = {field: self.headers.get(field) for field in fields}
        if not all(headers.values()) or headers["X-Lab-Phase"] not in dict(PHASES):
            return self.send_result(400)
        try:
            index = int(headers["X-Lab-Index"])
            timestamp = datetime.fromisoformat(headers["X-Lab-Time"].replace("Z", "+00:00"))
            if timestamp.utcoffset() != timedelta(0):
                return self.send_result(400)
        except ValueError:
            return self.send_result(400)

        if role == "payments":
            timed_out = headers["X-Lab-Phase"] == "incident" and index % 3 == 0
            if timed_out:
                log(role, headers, "provider_timeout", 504, "ERROR", "PAYMENT_TIMEOUT")
                return self.send_result(504)
            log(role, headers, "payment_authorized", 200)
            return self.send_result(200)

        status = request(self.server.upstream, headers)
        if role == "checkout" and index % 11 == 0:
            log(role, headers, "optional_cache_miss", status, "WARN", "CACHE_MISS")
        if status == 200:
            log(role, headers, "checkout_completed" if role == "checkout" else "response_sent", 200)
            return self.send_result(200)
        if status == 504:
            event = "payment_failed" if role == "checkout" else "request_failed"
            outward_status = 504 if role == "checkout" else 503
            log(role, headers, event, outward_status, "ERROR", "PAYMENT_TIMEOUT")
            return self.send_result(outward_status)
        log(role, headers, "upstream_unavailable", 502, "ERROR", "UPSTREAM_UNAVAILABLE")
        return self.send_result(502)


def serve(role):
    defaults = {"gateway": "http://checkout:8080/checkout", "checkout": "http://payments:8080/authorize"}
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Handler)
    server.role = role
    server.upstream = os.getenv("UPSTREAM_URL", defaults.get(role, ""))
    server.serve_forever()


def replay():
    run_id = uuid4().hex[:12]
    now = datetime.now(timezone.utc)
    boundary = now.replace(minute=(now.minute // 5) * 5, second=0, microsecond=0)
    start = boundary - timedelta(minutes=15)
    all_results = {}
    for phase_number, (phase, total) in enumerate(PHASES):
        results = Counter()
        for i in range(1, total + 1):
            stamp = start + timedelta(minutes=5 * phase_number, seconds=i * 10)
            timestamp = utc_text(stamp)
            headers = {
                "X-Lab-Time": timestamp,
                "X-Lab-Phase": phase,
                "X-Lab-Run": run_id,
                "X-Request-Id": f"{run_id}-{phase}-{i:02d}",
                "X-Lab-Index": str(i),
            }
            status = request(os.getenv("GATEWAY_URL", "http://gateway:8080/checkout"), headers)
            results[status] += 1
        all_results[phase] = dict(results)
    print(json.dumps({"run_id": run_id, "traffic_results": all_results}), flush=True)
    expected = {"baseline": {200: 12}, "incident": {200: 16, 503: 8}, "recovery": {200: 12}}
    return 0 if all_results == expected else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("gateway", "checkout", "payments", "traffic"))
    role = parser.parse_args().role
    if role == "traffic":
        return replay()
    serve(role)
    return 0


if __name__ == "__main__":
    sys.exit(main())
