"""Secret-safe Compose port scanner; reads expanded JSON only from stdin.

Never print or log Compose JSON: its environment section includes credentials.
This module performs no Docker, DB, or package mutations.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any


def find_published_services(compose: dict[str, Any], port: int) -> list[str]:
    services = compose.get("services")
    if not isinstance(services, dict):
        raise ValueError("services missing")
    found: list[str] = []
    for service_name, service in services.items():
        if not isinstance(service, dict):
            raise ValueError("invalid service")
        ports = service.get("ports") or []
        if not isinstance(ports, list):
            raise ValueError("invalid port configuration")
        for entry in ports:
            if not isinstance(entry, dict):
                # Docker Compose config --format json normally normalizes
                # all ports; refuse to silently accept an unknown format.
                raise ValueError("unsupported port representation")
            published = entry.get("published")
            if published is not None and str(published) == str(port):
                found.append(str(service_name))
    return sorted(set(found))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8501)
    options = parser.parse_args()
    try:
        compose = json.load(sys.stdin)
        if not isinstance(compose, dict):
            raise ValueError("invalid document")
        found = find_published_services(compose, options.port)
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeError):
        # Never include the JSON or parser exception in stdout/stderr.
        print("ERROR: Cannot validate Docker Compose published ports.", file=sys.stderr)
        return 3
    if found:
        # Service names only, never environment values, host paths or secrets.
        print("BLOCKED: host port is published by: " + ", ".join(found), file=sys.stderr)
        return 2
    print("OK: legacy host port is not published.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
