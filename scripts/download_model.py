"""Download and verify the YAMNet ONNX model and its AudioSet class map.

Usage:
    python scripts/download_model.py [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import (  # noqa: E402
    YAMNET_CLASS_MAP_SHA256,
    YAMNET_CLASS_MAP_URL,
    YAMNET_SHA256,
    YAMNET_URL,
    Settings,
)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_verified(
    url: str,
    destination: Path,
    expected_sha256: str,
    label: str,
    *,
    force: bool = False,
    attempts: int = 4,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and not force:
        if sha256_of(destination) == expected_sha256:
            print(f"[ok] {label} already present: {destination}")
            return
        print(f"[warn] {label} exists but failed its checksum; downloading again.")

    temporary = destination.with_name(destination.name + ".part")
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "acoustic-sentinel-model-downloader/0.1"}
            )
            print(f"[..] Downloading {label} (attempt {attempt}/{attempts})...")
            with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as out:
                total = int(response.headers.get("Content-Length") or 0)
                received = 0
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    out.write(chunk)
                    received += len(chunk)
            digest = sha256_of(temporary)
            if digest != expected_sha256:
                temporary.unlink(missing_ok=True)
                raise ValueError(
                    f"checksum mismatch for {label}: got {digest}, expected {expected_sha256}"
                )
            os.replace(temporary, destination)
            size_mb = destination.stat().st_size / (1024 * 1024)
            print(f"[ok] Saved {label} ({size_mb:.1f} MB) to {destination}")
            return
        except Exception as exc:  # network and checksum failures are retried
            last_error = exc
            temporary.unlink(missing_ok=True)
            if attempt < attempts:
                delay = 2 * attempt
                print(f"[!!] Attempt {attempt} failed: {exc}. Retrying in {delay}s...")
                time.sleep(delay)

    raise SystemExit(f"Could not download {label}: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download YAMNet ONNX model files.")
    parser.add_argument("--force", action="store_true", help="Re-download even if files exist.")
    args = parser.parse_args()

    settings = Settings.from_env()
    model_dir = settings.model_path.parent
    class_map_path = settings.class_map_path

    # Keep both files in the same directory even if env vars point to different folders.
    if class_map_path.parent != model_dir:
        class_map_path = model_dir / class_map_path.name

    download_verified(
        YAMNET_URL, settings.model_path, YAMNET_SHA256, "YAMNet ONNX model", force=args.force
    )
    download_verified(
        YAMNET_CLASS_MAP_URL,
        class_map_path,
        YAMNET_CLASS_MAP_SHA256,
        "YAMNet class map",
        force=args.force,
    )
    print("Model files are ready. Start the app with: uvicorn app.main:app --reload")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
