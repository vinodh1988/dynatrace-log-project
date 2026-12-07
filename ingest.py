"""Send one synthetic lab run to the Dynatrace SaaS Logs API."""
import argparse
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app import LAB


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="JSON Lines exported from Compose")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    records = []
    with args.file.open(encoding="utf-8-sig") as source:
        for line in source:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("lab") == LAB and event.get("run_id") == args.run_id:
                records.append(event)
                if len(records) > 200:
                    parser.error("Refusing to send more than 200 records for one run.")
    if not records:
        parser.error("No matching lab records.")
    if args.dry_run:
        print(f"{len(records)} synthetic records selected; no upload performed.")
        return 0

    tenant = os.getenv("DT_ENVIRONMENT_ID", "")
    token = os.getenv("DT_LOG_INGEST_TOKEN", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,31}", tenant):
        parser.error("Set DT_ENVIRONMENT_ID to your Dynatrace SaaS environment ID.")
    if not token:
        parser.error("Set DT_LOG_INGEST_TOKEN to an ingest token.")
    scheme = os.getenv("DT_TOKEN_SCHEME", "Api-Token")
    if scheme not in {"Api-Token", "Bearer"}:
        parser.error("DT_TOKEN_SCHEME must be Api-Token or Bearer.")

    request = Request(
        f"https://{tenant}.live.dynatrace.com/api/v2/logs/ingest",
        data=json.dumps(records).encode("utf-8"),
        headers={"Authorization": f"{scheme} {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=20) as response:
            print(f"HTTP {response.status} for {len(records)} synthetic log records.")
    except HTTPError as error:
        parser.exit(1, f"Dynatrace rejected the batch with HTTP {error.code}.\n")
    except URLError as error:
        parser.exit(1, f"Could not reach the ingestion endpoint: {error.reason}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
