# Acoustic Sentinel

**Acoustic deforestation and poaching detector — local MVP prototype.**

Acoustic Sentinel screens a recorded clip for chainsaw, gunshot/explosive, vehicle/engine, and human-voice signatures using [YAMNet](https://www.kaggle.com/models/google/yamnet/tensorFlow2/yamnet/1) running locally through ONNX Runtime. It turns the results into a waveform timeline, reviewable events, and alerts that a ranger or analyst can acknowledge in a browser dashboard. On Raspberry Pi 5, the optional **Official Raspberry Pi AI Camera (Sony IMX500)** adds on-demand object detection on the camera's neural accelerator, with snapshots, bounding boxes, and unified visual alerts.

> **Decision support only — not evidence.** YAMNet is a general AudioSet classifier, not a field-validated poaching or logging detector. Thresholds are starting heuristics. Always verify detections with trained people before acting. See [Limitations and safety](#limitations-and-safety).

![Acoustic Sentinel — local-first forest acoustic intelligence](docs/screenshots/cover.png)

## What works in this MVP

- Local FastAPI server and a dependency-free browser dashboard (`app/static/`), designed for laptop/desktop use and usable down to phone widths.
- Drag-and-drop or file-picker upload (WAV, FLAC, OGG, MP3, AIFF; default limits 50 MB and 5 minutes) with optional site/patrol-sector label.
- Four bundled demo clips that run end to end with one click.
- YAMNet inference on CPU via ONNX Runtime — no TensorFlow, no ffmpeg, and no runtime internet access after setup.
- Per-frame class scores grouped into four conservation signal categories, merged into time-ranged events, with configurable event and alert thresholds.
- Risk summary (`none` / `low` / `medium` / `high` / `critical`), peak-confidence gauge, waveform + event timeline, playable audio, event list, and alert cards.
- Alert feed with **Open / All** filters and an **Acknowledge** action (the API also supports setting an alert back to unacknowledged).
- SQLite history of analyses, events, alerts, and waveforms; reopen any recent recording from the activity table.
- **Raspberry Pi AI Camera (Sony IMX500)** integration: `POST /api/vision/capture` captures a JPEG snapshot and reads COCO object detections produced on the IMX500 on-camera NPU (SSD MobileNetV2 FPNLite 320x320). The dashboard overlays bounding boxes, saves snapshots under `data/vision/`, and adds person/vehicle visual alerts to the same alert feed. The Pi CPU is not used for vision inference.
- Offline CLI for batch screening and JSON export.
- Offline unit, API, and real-model integration tests (camera tests use a deterministic fake vision provider).

## Screenshots

![Acoustic Sentinel dashboard overview](docs/screenshots/dashboard.png)

| Chainsaw demo — timeline, events, and alert feed | Gunshot demo — critical alert |
| --- | --- |
| ![Chainsaw analysis with waveform timeline and alert feed](docs/screenshots/chainsaw-analysis.png) | ![Gunshot analysis raising a critical alert](docs/screenshots/critical-alert.png) |

## Demo video

[![Watch the 30-second Acoustic Sentinel demo](docs/demo/poster.jpg)](docs/demo/acoustic-sentinel-demo.mp4)

A 30-second walkthrough using the bundled demo clips on a local CPU: run the gunshot demo to a critical alert, acknowledge it after review, then run the chainsaw demo to a high-priority timeline and alert feed. The clip is captioned and silent.

## Quick start (Windows PowerShell)

Prerequisites: **Python 3.12+** (developed and tested on Python 3.13) and internet access for the one-time dependency/model download. Python 3.14 was not used for testing.

```powershell
cd C:\Users\joelz\Projects\acoustic-deforestation-poaching-detector

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python scripts\download_model.py

python -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. Interactive API docs are at <http://127.0.0.1:8000/docs> and the health check is at <http://127.0.0.1:8000/api/health>.

If PowerShell blocks the activation script, skip activation and call the environment directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\download_model.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

### macOS / Linux

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/download_model.py
python -m uvicorn app.main:app --reload
```

### Model files

`scripts/download_model.py` downloads and verifies two files into `models/` (about 15 MB total):

- `yamnet.onnx` — ONNX conversion of YAMNet from Hugging Face `zeropointnine/yamnet-onnx`
- `yamnet_class_map.csv` — the 521 AudioSet class names

The script checks pinned SHA-256 hashes (see `app/config.py`), retries transient failures, and is idempotent. Model files are intentionally git-ignored. If they are missing, the server still starts in a degraded state and `/api/health` reports `model_available: false`.

## Raspberry Pi 5 (headless)

The same dashboard runs on a Raspberry Pi 5 (4 GB+, 64-bit Debian 13 / Raspberry Pi OS, Python 3.12+). Verified on a Pi 5 Model B with Python 3.13.5: all dependencies install from wheels and the test suite passes.

```bash
git clone https://github.com/joelgithub00/acoustic-deforestation-poaching-detector.git
cd acoustic-deforestation-poaching-detector
bash scripts/install_pi5.sh
```

`install_pi5.sh` installs the Raspberry Pi AI Camera packages (`imx500-all`, `python3-opencv`) when apt is available, creates `.venv`, installs `requirements.txt`, downloads and verifies the YAMNet model, and installs a `systemd` service bound to `0.0.0.0:8000` with 4 ONNX Runtime threads (`PORT` and `ACOUSTIC_INFERENCE_THREADS` can be overridden). Open `http://<pi-ip>:8000` from another device on the same LAN or Tailscale. The Pi needs no sound card; audio plays in your browser. Data stays on the Pi under `data/` (`detector.db`, `uploads/`, and `vision/` for camera snapshots).

### Official Raspberry Pi AI Camera (Sony IMX500)

The AI Camera connects to a Pi 5 `CAM/DISP` CSI port and runs object detection in its on-camera neural accelerator. It must be connected **before powering on the Pi** (Pi 5 CSI cameras are not hot-pluggable), then check:

```bash
rpicam-hello --list-cameras   # should list: imx500 [4056x3040]
sudo systemctl restart acoustic-sentinel.service
```

The dashboard's **AI camera** panel shows either **IMX500 ready** or **Camera not connected** with setup guidance. Click **Scan camera** to capture a snapshot and see bounding boxes and detections. Person detections at ≥ 55% confidence raise high-severity visual alerts; vehicle detections at ≥ 55% raise medium-severity visual alerts. Animals, equipment, and other COCO objects are context only. All visual alerts join the same alert feed and can be acknowledged.

The app runs in `.venv` but loads Picamera2 and system OpenCV from `/usr/lib/python3/dist-packages`; no extra Python packages are added to `requirements.txt`. If the camera is absent, the model is missing, or Picamera2 fails to import, `/api/health` still reports `status: "ok"` for audio and reports vision as unavailable with an actionable hint. You can disable vision probing with `ACOUSTIC_VISION_ENABLED=0`.

See [docs/PI5.md](docs/PI5.md) for install details, AI Camera setup, API endpoints, verified timings, data inspection, service commands, and security/microphone notes.

## Using the dashboard

1. Optionally enter a **site or patrol sector** (for example, `Demo - Logging road`).
2. Drop an audio recording onto the drop zone, use **Choose file**, or click one of the sample recording chips (**Gunshot**, **Chainsaw**, **Vehicle**, **Forest ambience**).
3. Click **Analyze recording**. The result panel shows the risk summary, audio player, waveform with highlighted event windows, detected events, and raised alerts.
4. In the **Alert feed**, click **Acknowledge** once an alert has been reviewed. Switch between **Open** and **All** to see open versus acknowledged alerts. The stat cards, camera panel, and **Recent recordings** table refresh after each analysis or alert change. Reopening an alert (`{"status":"unacknowledged"}`) is currently available through the API, not the dashboard.
5. On a Raspberry Pi with an IMX500 AI Camera, use the **AI camera** panel: enter an optional site and click **Scan camera**. The latest snapshot appears with bounding-box overlays, detected objects, and a visual risk summary; recent captures are listed below. Visual alerts in the alert feed include **AI camera** and **View snapshot** controls.
6. Click a file name in **Recent recordings** to reopen a saved analysis, including its events, alerts, waveform, and audio.

Recordings, camera snapshots, and the SQLite database stay on this machine under `data/` by default. There is no cloud upload and no external alert delivery.

## Demo clips and expected results

These results were observed with the pinned model and the files in `app/static/demo/` (and `samples/`). Scores are deterministic; timestamps are rounded and depend only on the clip.

| Demo chip | File | Observed result |
| --- | --- | --- |
| **Gunshot** | `gunshot_incident.wav` (2.8 s) | **Critical** · 1 alert: possible gunshot/explosive, 0.5–2.4 s, 69%. YAMNet's top class is actually **Fireworks** — which is why the gunshot group includes blast/firework classes. |
| **Chainsaw** | `chainsaw_sector.wav` (5 s) | **High** · 3 alerts plus 1 below-threshold event: Vehicle alert 0.0–1.4 s at 79% (medium), Chainsaw alert 1.4–2.4 s at 42%, Chainsaw alert 3.4–4.8 s at 36%, and a below-threshold Engine event at 42%. |
| **Vehicle** | `engine_vehicle.wav` (5 s; a garbage-truck engine) | **Medium** · 1 alert: vehicle/engine activity, 0.0–5.0 s, 88% (`Vehicle`). |
| **Forest ambience** | `forest_ambience.wav` (5 s; birdsong) | **None** · no events and no alerts. |

The chainsaw demo illustrates both the value and the weakness of the general model: it finds the saw, but also raises a vehicle alert at the start and scores chainsaw confidence well below a typical production threshold. The demo clips are public urban/ambient recordings, not forest field data. See [samples/ATTRIBUTION.md](samples/ATTRIBUTION.md) for sources and licenses.

## CLI

Analyze audio without running the server (model files must already be downloaded):

```powershell
.\.venv\Scripts\python.exe -m app.cli analyze samples\gunshot_incident.wav --site "Patrol sector 4"
.\.venv\Scripts\python.exe -m app.cli analyze samples\gunshot_incident.wav samples\chainsaw_sector.wav --json
```

With the virtual environment activated, use `python -m app.cli ...`. On Unix-like shells, `samples/*.wav` can be expanded by the shell; on Windows, list files explicitly. The CLI returns exit code `0` when analysis succeeds, `1` if any input file fails, and `2` if the model cannot load. It does not write to the dashboard database.

Example output for the gunshot demo:

```text
gunshot_incident.wav  (2.8 s)
  Risk: CRITICAL - Critical signature detected (peak confidence 69%)
  Events (1):
    0.5s - 2.4s  [CRITICAL] Gunshot / explosive    Fireworks                     69%  ALERT
  Alerts (1):
    - Possible gunshot or explosive: Impulsive gunshot- or blast-like sound detected from 0.5s to 2.4s (YAMNet label: Fireworks, 69% confidence). Treat as critical and verify with local rangers before acting.
```

## API

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Engine status, model info, limits, category thresholds, demo clips |
| `POST` | `/api/analyses` | Multipart upload: `file` (required), `site` (optional form field); returns analysis with events, alerts, and waveform |
| `GET` | `/api/analyses?limit=20` | Recent analyses, newest first (`limit` 1–100) |
| `GET` | `/api/analyses/{id}` | One analysis with its events, alerts, and waveform |
| `GET` | `/api/analyses/{id}/audio` | Original audio for playback |
| `GET` | `/api/alerts?limit=30&status=unacknowledged&source=vision` | Unified audio + visual alerts, newest first; optional status (`unacknowledged`/`acknowledged`) and source (`audio`/`vision`) filters |
| `PATCH` | `/api/alerts/{id}` | Body `{"status": "acknowledged"}` or `{"status": "unacknowledged"}` (works for audio and visual alerts) |
| `GET` | `/api/stats` | Totals for audio analyses, combined alerts/open/critical alerts, and combined events/detections |
| `GET` | `/api/vision/status` | IMX500 camera availability, model, thresholds, and visual categories |
| `POST` | `/api/vision/capture` | Optional form field `site`; capture a snapshot, run IMX500 object detection, save image + observation, and return detections/alerts |
| `GET` | `/api/vision/observations?limit=20` | Recent camera observations with detections and alerts, newest first |
| `GET` | `/api/vision/observations/{id}` | One camera observation |
| `GET` | `/api/vision/observations/{id}/image` | Saved JPEG snapshot for the observation |

The UI is served at `/` and static assets at `/static/*`; demo audio is served at `/demo/*`. `/api/health` also includes a `vision` block with camera availability, model details, and troubleshooting hints. Upload errors return JSON `detail` messages with 400, 413, 500, or 503 status codes; a missing camera returns 503 from `/api/vision/capture`.

## How detection works

1. **Decode:** `soundfile` reads the file, channels are averaged to mono, and `scipy.signal.resample_poly` converts it to 16 kHz. A 160-bucket normalized peak envelope is saved for the dashboard waveform. Validation rejects unsupported extensions, empty/corrupt files, and recordings over the duration limit.
2. **Score:** YAMNet runs on 0.96-second patches with a 0.48-second hop, producing 521 class scores per frame. Recordings shorter than 0.96 s are zero-padded for inference. Frame windows are clipped to the actual recording duration.
3. **Group and merge:** For each category and frame, the highest-scoring class in that category is used. Frames at or above the category's event threshold are active; Active frames are merged into one event when the uncovered gap between their time windows is at most 0.25 s. An event's confidence is the highest frame score in the run, and its label is the class that scored highest at that peak frame.
4. **Alert:** An event raises an alert when its confidence reaches the category's alert threshold and alerts are enabled for that category.
5. **Summarize:** Overall risk is the highest severity among alerting events. If there are events but no alerts, risk is `low`; with no events it is `none`. `risk_score` is the highest alert confidence (or highest event confidence when there are no alerts). Human-voice events never alert.

### AI Camera vision pipeline (Raspberry Pi 5)

1. **Detect:** Picamera2 opens the IMX500 with the official `imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk` network. The RPK is uploaded to the camera, and SSD MobileNetV2 FPNLite 320x320 object detection runs in the IMX500's neural accelerator rather than the Pi CPU.
2. **Capture:** A request yields both the main-stream ISP image and `CnnOutputTensor` detections. Boxes are converted to normalized `(x, y, w, h)` coordinates relative to the snapshot.
3. **Classify:** Raw COCO labels are grouped in `app/vision.py`: `person` (high, alerts ≥ 55%), `vehicle` (medium, alerts ≥ 55%), `animal` and `equipment` (low, context only), and `object` (other low context). Raw detections below `ACOUSTIC_VISION_THRESHOLD` (default 0.5) are dropped.
4. **Persist & alert:** The JPEG is saved under `data/vision/`, metadata/detections go into `vision_observations`, and alerting categories create one summarized alert per category in `vision_alerts` (e.g. `2 people` uses the highest-confidence detection label). Visual alerts share `/api/alerts` with audio alerts and carry `source: "vision"`.
5. **Review:** The dashboard overlays boxes on the snapshot and lists each detection with confidence and context/alert status. Visual alerts are decision support only.

### Starting thresholds

All values live in `app/config.py` (audio) and `app/vision.py` (visual categories); thresholds are also returned by `/api/health`. They are **heuristic starting points**, not locally calibrated values.

| Category | Severity | Event ≥ | Alert ≥ | Mapped YAMNet classes |
| --- | --- | --- | --- | --- |
| Gunshot / explosive | critical | 0.25 | 0.45 | Gunshot, gunfire; Machine gun; Artillery fire; Cap gun; Explosion; Fireworks; Firecracker |
| Chainsaw / sawing | high | 0.15 | 0.28 | Chainsaw; Sawing |
| Vehicle / engine | medium | 0.30 | 0.55 | Vehicle; Boat, Water vehicle; Motorboat, speedboat; Motor vehicle (road); Car; Car passing by; Truck; Bus; Motorcycle; Helicopter; Engine; Light/Medium/Heavy engine; Engine starting |
| Human activity | low | 0.45 | disabled | Speech; Child speech, kid speaking; Conversation; Shout; Yell; Children shouting; Screaming; Hubbub, speech noise, speech babble |

## Configuration

Copy `.env.example` to `.env` and start with `uvicorn app.main:app --env-file .env`, or set environment variables in your shell. Paths are resolved from the directory where you launch the server (defaults are anchored to the project root).

| Variable | Default | Purpose |
| --- | --- | --- |
| `ACOUSTIC_DATA_DIR` | `<project>/data` | Runtime data directory |
| `ACOUSTIC_DB_PATH` | `<data>/detector.db` | SQLite database file |
| `ACOUSTIC_UPLOAD_DIR` | `<data>/uploads` | Stored audio uploads |
| `ACOUSTIC_MODEL_DIR` | `<project>/models` | Model directory |
| `ACOUSTIC_MODEL_PATH` | `<model_dir>/yamnet.onnx` | ONNX model file |
| `ACOUSTIC_CLASS_MAP_PATH` | `<model_dir>/yamnet_class_map.csv` | Class-name map |
| `ACOUSTIC_MAX_UPLOAD_MB` | `50` | Maximum upload size |
| `ACOUSTIC_MAX_DURATION_S` | `300` | Maximum recording length in seconds |
| `ACOUSTIC_INFERENCE_THREADS` | `2` | ONNX Runtime CPU intra-op threads |
| `ACOUSTIC_VISION_DIR` | `<data>/vision` | Stored AI Camera JPEG snapshots |
| `ACOUSTIC_VISION_MODEL` | `/usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk` | IMX500 object-detection RPK model |
| `ACOUSTIC_VISION_THRESHOLD` | `0.5` | Minimum COCO detection confidence passed to visual analysis |
| `ACOUSTIC_VISION_ENABLED` | `1` | Set `0`/`false` to disable AI Camera probing and capture |

To reset all local history, stop the server and delete the `data/` directory (the app recreates it on the next start).

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Current suite: **43 passed, 1 warning** (a third-party Starlette deprecation notice from `fastapi.testclient`). Coverage includes audio decoding/validation/resampling, peak envelopes, category mapping and class-map validation, frame merging/threshold/risk logic, API upload/history/alert/stats/error paths, visual detection grouping/thresholds, AI Camera capture/snapshot/alert/acknowledgement/503-unavailable API paths with a fake vision provider, and real-model end-to-end checks against all four demo clips. Integration tests skip automatically if the model files are absent. Set `ACOUSTIC_*` environment variables only if needed; tests use temporary data directories.

## Project structure

```text
app/
  __init__.py          package version
  audio.py             decode, mono/resample, limits, waveform peaks
  cli.py               offline batch CLI
  config.py            settings, categories, thresholds, demo metadata, model hashes
  detector.py          YAMNet ONNX session, event merging, risk summary, alert text
  vision.py            IMX500 Picamera2 provider, COCO mapping, visual risk/alert logic
  main.py              FastAPI app factory, routes, static/demo serving
  schemas.py           Pydantic API models
  storage.py           SQLite schema and CRUD (audio + vision tables)
  static/
    index.html         dashboard markup
    styles.css         dark responsive styling
    app.js             dashboard logic (no framework or build step)
    demo/              four demo WAV files
models/                downloaded YAMNet files (git-ignored)
samples/               copies of demo WAVs + ATTRIBUTION.md
scripts/
  download_model.py    downloads and SHA-256-verifies model files
  install_pi5.sh       Raspberry Pi 5 one-shot install + systemd service
docs/
  PI5.md               Raspberry Pi 5 deployment and data guide
  screenshots/         README / LinkedIn images
  demo/                30-second demo video and poster
tests/                 pytest suite (fakes for API tests, real model for integration)
data/                  runtime database, audio uploads, and camera snapshots (git-ignored, created on first run)
requirements.txt       runtime dependencies
requirements-dev.txt   test dependencies
.env.example           optional environment overrides
```

## Limitations and safety

- **Not field-validated.** YAMNet is trained on AudioSet general audio; there is no rainforest-specific training or evaluation here, no accuracy/precision/recall figures, and no claim of fitness for enforcement. Validate on local recordings before relying on it.
- **Domain mismatch is visible in the demos.** The gunshot demo is classified as Fireworks; real distant, suppressed, or forest-reflected gunshots may be missed or mislabeled. Fireworks, firecrackers, backfires, hammering, and other blasts can trigger critical alerts.
- **False positives and misses are expected.** The chainsaw demo also raises a vehicle alert, and low chainsaw thresholds are a deliberate trade-off to surface weak signals. Engines, machinery, music, and other sounds can trigger similar alerts. Keep human review in the loop and tune thresholds against labeled local clips.
- **Coarse localization.** Events are built from overlapping 0.96 s windows, so boundaries are approximate and overlapping categories can describe the same sound. There is no direction, distance, or species identification.
- **File uploads and on-demand camera snapshots only.** There is no live microphone, streaming sensor, continuous camera recording, or background monitoring; every audio analysis is a manual upload or CLI invocation, and every camera observation is a manual **Scan camera** request. Maximum 5 minutes per audio file by default.
- **AI Camera caveats.** The IMX500 model is a general-purpose COCO detector (80 object classes), not a field-validated poaching or weapons detector. People and vehicles have many benign explanations; backpack/knife detections are not weapon classification proof. Detection quality depends on lighting, distance, camera angle, and mounting. Visual alerts and thresholds are heuristic starting points. The AI Camera was integrated while the test Pi had no camera physically connected; real-camera verification is pending connection. Hardware support requires Raspberry Pi OS `imx500-all`, `python3-opencv`, and Picamera2, and is not available on Windows/macOS laptops.
- **Local single-user tool.** No authentication, roles, TLS, rate limiting, or multi-user concurrency controls. Do not expose the server to a public network as-is. Uploads, camera snapshots, and the database are stored unencrypted under `data/` and kept until you delete them; there is no delete/retention API.
- **In-app alerts only.** Alerts appear in the dashboard and API. There is no SMS, email, push, or ranger-dispatch integration. Acknowledgement is a manual local status toggle, not incident command workflow.
- **Format support depends on `soundfile`/libsndfile.** WAV demos are verified end to end; other listed formats depend on the bundled libsndfile build. Browser playback additionally depends on the browser's codecs.
- **Synchronous processing.** Each upload is decoded and scored in a request thread; large files take longer, and concurrent uploads compete for CPU. Model loading adds a few seconds at server start.
- **UI testing.** Checked in headless Chromium at widths from 390 to 1440 CSS pixels. Other browsers and screen readers were not exhaustively tested.
- **Not legal evidence.** Treat every alert as a prompt for human verification, not proof of illegal activity.

## Attribution and licensing

- Demo audio sources, authors, modifications, and licenses are documented in [samples/ATTRIBUTION.md](samples/ATTRIBUTION.md).
- The ESC-50-derived clips are **non-commercial** (CC BY-NC 3.0 dataset license) and should be replaced before any commercial distribution.
- YAMNet ONNX is provided by the Hugging Face mirror `zeropointnine/yamnet-onnx` under Apache-2.0; model files are downloaded by the user's machine and are not included in this repository.
- No license file has been added for this project's own source code yet.
