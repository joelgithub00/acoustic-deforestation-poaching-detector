"""Offline command-line analysis for one or more audio files.

Usage:
    python -m app.cli analyze samples/chainsaw_sector.wav --site "Logging road"
    python -m app.cli analyze samples/*.wav --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .audio import AudioError, load_audio
from .config import Settings, risk_copy
from .detector import DetectorError, DetectionResult, YamnetDetector, describe_alert


def _format_seconds(value: float) -> str:
    if value >= 60:
        minutes, seconds = divmod(value, 60)
        return f"{int(minutes)}:{seconds:04.1f}"
    return f"{value:.1f}s"


def _event_payload(event: Any) -> dict[str, Any]:
    payload = event.to_dict()
    payload["alert"] = bool(event.alert)
    return payload


def analyze_files(arguments: argparse.Namespace) -> int:
    settings = Settings.from_env()
    try:
        detector = YamnetDetector(
            arguments.model or settings.model_path,
            settings.class_map_path,
            inference_threads=settings.inference_threads,
        )
    except DetectorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    results: list[dict[str, Any]] = []
    exit_code = 0

    for raw_path in arguments.files:
        path = Path(raw_path)
        try:
            decoded = load_audio(
                path,
                target_sr=settings.target_sample_rate,
                max_duration_s=settings.max_duration_s,
            )
            result: DetectionResult = detector.analyze(decoded.samples, decoded.duration_s)
        except (AudioError, DetectorError) as exc:
            print(f"[error] {path}: {exc}", file=sys.stderr)
            exit_code = 1
            continue

        risk = risk_copy(result.risk_level)
        alerts = []
        for event in result.events:
            if event.alert:
                title, message = describe_alert(event)
                alerts.append({"title": title, "message": message, "event": _event_payload(event)})

        results.append(
            {
                "file": str(path),
                "site": arguments.site,
                "duration_s": round(decoded.duration_s, 3),
                "risk_level": result.risk_level,
                "risk_label": risk["label"],
                "risk_score": result.risk_score,
                "alert_count": result.alert_count,
                "events": [_event_payload(event) for event in result.events],
                "alerts": alerts,
            }
        )

        if not arguments.as_json:
            print(f"\n{path.name}  ({decoded.duration_s:.1f} s)")
            print(f"  Risk: {result.risk_level.upper()} - {risk['label']} (peak confidence {result.risk_score:.0%})")
            if not result.events:
                print("  Events: none above the detection thresholds")
                continue
            print(f"  Events ({len(result.events)}):")
            for event in result.events:
                marker = "ALERT" if event.alert else "event"
                print(
                    f"    {_format_seconds(event.start_s)} - {_format_seconds(event.end_s)}  "
                    f"[{event.severity.upper():8s}] {event.category_label:22s} "
                    f"{event.label:28s} {event.confidence:4.0%}  {marker}"
                )
            if alerts:
                print(f"  Alerts ({len(alerts)}):")
                for alert in alerts:
                    print(f"    - {alert['title']}: {alert['message']}")

    if arguments.as_json:
        payload: Any = results[0] if len(results) == 1 else results
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Offline YAMNet acoustic screening for deforestation and poaching signals.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze = subparsers.add_parser(
        "analyze", help="Analyze audio files without starting the web server."
    )
    analyze.add_argument("files", nargs="+", help="Audio file paths (WAV, FLAC, OGG, MP3, AIFF).")
    analyze.add_argument("--site", default="Offline analysis", help="Label shown with results.")
    analyze.add_argument("--json", action="store_true", dest="as_json", help="Print JSON output.")
    analyze.add_argument("--model", default=None, help="Optional override path to yamnet.onnx.")
    analyze.set_defaults(func=analyze_files)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    return int(arguments.func(arguments))


if __name__ == "__main__":
    raise SystemExit(main())
