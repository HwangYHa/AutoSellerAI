"""Secret-safe Compose port validation.

For production use, capture expanded Compose JSON in *Python subprocess memory*
rather than a Windows PowerShell 5.1 native pipeline, which can recode stdin.
Never print or log the captured stdout/stderr: they may contain credentials.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any


def _port_is_in_range(published: Any, target: int) -> bool:
    if published is None:
        return False
    value = str(published).strip()
    if value.isdecimal():
        return int(value) == target
    if "-" in value:
        start, separator, end = value.partition("-")
        if separator and start.isdecimal() and end.isdecimal():
            return int(start) <= target <= int(end)
    # Refuse malformed port specifications rather than falsely declaring safe.
    raise ValueError("unsupported published port")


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
            raise ValueError("invalid ports")
        for entry in ports:
            if not isinstance(entry, dict):
                raise ValueError("unsupported port format")
            if _port_is_in_range(entry.get("published"), port):
                found.append(str(service_name))
    return sorted(set(found))


def capture_compose_config() -> dict[str, Any]:
    """Run Compose without leaking child process output or warning messages."""
    try:
        completed = subprocess.run(
            ["docker", "compose", "config", "--format", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=45,
            check=False,
        )
        if completed.returncode != 0:
            raise ValueError("compose failed")
        # json.loads(bytes) handles UTF-8/UTF-16 BOMs without Windows shell
        # encoding or line-splitting corruption.
        result = json.loads(completed.stdout)
        if not isinstance(result, dict):
            raise ValueError("invalid config")
        return result
    except (OSError, subprocess.TimeoutExpired, ValueError, UnicodeError) as exc:
        # Do not include the original exception: it may embed sensitive content.
        raise ValueError("unable to inspect Compose configuration") from None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--from-compose", action="store_true",
                        help="Capture Docker Compose config in Python process memory")
    options = parser.parse_args()
    try:
        compose = capture_compose_config() if options.from_compose else json.load(sys.stdin)
        if not isinstance(compose, dict):
            raise ValueError("invalid document")
        found = find_published_services(compose, options.port)
    except (ValueError, TypeError, UnicodeError):
        print("ERROR: Could not inspect Docker Compose published ports. No changes made.", file=sys.stderr)
        return 3
    if found:
        # Only a generic port status; no environment, host paths or credentials.
        print(f"BLOCKED: host port {options.port} is published. No changes made.", file=sys.stderr)
        return 2
    print(f"OK: host port {options.port} is not published.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
