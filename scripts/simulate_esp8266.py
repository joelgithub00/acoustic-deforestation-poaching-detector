#!/usr/bin/env python3
"""Simulate an ESP8266 field node against a running Acoustic Sentinel server.

Useful for testing the laptop dashboard and API before the NodeMCU board is
flashed or connected to WiFi. Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def post_json(base_url: str, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {exc.code} for {url}: {body}", file=sys.stderr)
        raise SystemExit(1) from exc


def build_payload(args: argparse.Namespace, *, event: bool = False) -> dict[str, Any]:
    percent = max(0.0, min(100.0, float(args.sound_percent)))
    raw = int(round(percent / 100.0 * 1023))
    fix = not args.no_fix
    gps = {
        "fix": fix,
        "latitude": args.lat if fix else None,
        "longitude": args.lon if fix else None,
        "altitude_m": 120.5 if fix else None,
        "speed_kmh": 0.0 if fix else None,
        "course_deg": 0.0 if fix else None,
        "satellites": args.satellites if fix else 0,
        "hdop": 0.9 if fix else None,
        "age_ms": 850 if fix else None,
    }
    payload: dict[str, Any] = {
        "device_id": args.device_id,
        "site": args.site,
        "firmware_version": "simulator",
        "ip": "127.0.0.1",
        "rssi_dbm": -52,
        "uptime_ms": int(time.monotonic() * 1000) % 4_000_000_000,
        "free_heap": 32000,
        "sound_raw": raw,
        "sound_percent": round(percent, 1),
        "threshold_percent": args.threshold,
        "sound_detected": event,
        "buzzer_on": event,
        "gps": gps,
    }
    if event:
        payload.update(
            {
                "kind": "sound_threshold",
                "peak_raw": min(1023, raw + 40),
                "duration_ms": 120,
            }
        )
    return payload


def print_ack(label: str, status: int, body: dict[str, Any]) -> None:
    print(f"{label}: HTTP {status} -> {json.dumps(body, ensure_ascii=False)}")
    buzzer_ms = int(body.get("buzzer_ms") or 0)
    if buzzer_ms > 0:
        print(f"  Laptop requested a {buzzer_ms} ms buzzer pulse on the next node check-in.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--device-id", default="esp8266-sim01")
    parser.add_argument("--site", default="Simulated field node")
    parser.add_argument("--lat", type=float, default=12.345678)
    parser.add_argument("--lon", type=float, default=-67.890123)
    parser.add_argument("--satellites", type=int, default=9)
    parser.add_argument("--sound-percent", type=float, default=72.0)
    parser.add_argument("--threshold", type=float, default=30.0)
    parser.add_argument("--no-fix", action="store_true", help="Report GPS without a fix")
    parser.add_argument("--events", type=int, default=1, help="Number of sound events to send")
    parser.add_argument("--interval", type=float, default=5.0, help="Seconds between events")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Keep sending telemetry every --interval seconds after events (Ctrl+C to stop)",
    )
    args = parser.parse_args()

    status, body = post_json(args.base_url, "/api/esp/telemetry", build_payload(args))
    print_ack("Telemetry", status, body)

    for index in range(max(0, args.events)):
        if index and args.interval > 0:
            time.sleep(args.interval)
        status, body = post_json(args.base_url, "/api/esp/events", build_payload(args, event=True))
        print_ack(f"Event {index + 1}", status, body)
        alert = body.get("alert") or {}
        if alert.get("id"):
            print(f"  Unified alert {alert['id']} ({alert.get('status')})")

    if args.watch:
        print("Watching for laptop buzzer commands; press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(max(0.5, args.interval))
                status, body = post_json(args.base_url, "/api/esp/telemetry", build_payload(args))
                print_ack("Telemetry", status, body)
        except KeyboardInterrupt:
            print("\nStopped simulator.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
