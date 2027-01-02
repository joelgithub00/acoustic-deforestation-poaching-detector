# Acoustic Sentinel

**Acoustic deforestation and poaching detector — local MVP prototype.**

Acoustic Sentinel screens a recorded clip for chainsaw, gunshot/explosive, vehicle/engine, and human-voice signatures using [YAMNet](https://www.kaggle.com/models/google/yamnet/tensorFlow2/yamnet/1) running locally through ONNX Runtime. It turns the results into a waveform timeline, reviewable events, and alerts that a ranger or analyst can acknowledge in a browser dashboard. The laptop version can also receive WiFi telemetry and GPS-tagged loud-sound events from an ESP8266 field node (LM393 sound sensor, NEO-6M GPS, active buzzer) and show them in the same dashboard and alert feed.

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
- **ESP8266 field node integration** on the laptop build: WiFi telemetry, live LM393 sound level, NEO-6M GPS fix/coordinates, node health, recent sensor events, a **Test buzzer** command, and field alerts merged into the unified alert feed. Includes ready-to-flash Arduino firmware and a no-hardware simulator.
- SQLite history of analyses, events, alerts, waveforms, field nodes, and field events; reopen any recent recording from the activity table.
- Offline CLI for batch screening and JSON export.
- Offline unit, API, and real-model integration tests.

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

python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open <http://127.0.0.1:8000>. Interactive API docs are at <http://127.0.0.1:8000/docs> and the health check is at <http://127.0.0.1:8000/api/health>. The `--host 0.0.0.0` binding lets an ESP8266 node on the same trusted LAN reach the server; if you are only using uploads, `--host 127.0.0.1` is sufficient. Do not expose port 8000 to the internet.

If PowerShell blocks the activation script, skip activation and call the environment directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\download_model.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### macOS / Linux

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/download_model.py
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Model files

`scripts/download_model.py` downloads and verifies two files into `models/` (about 15 MB total):

- `yamnet.onnx` — ONNX conversion of YAMNet from Hugging Face `zeropointnine/yamnet-onnx`
- `yamnet_class_map.csv` — the 521 AudioSet class names

The script checks pinned SHA-256 hashes (see `app/config.py`), retries transient failures, and is idempotent. Model files are intentionally git-ignored. If they are missing, the server still starts in a degraded state and `/api/health` reports `model_available: false`.

## Using the dashboard

1. **Field node panel:** when an ESP8266 node is powered and connected to the same WiFi, its status, LM393 sound meter, NEO-6M GPS position, node health, and recent sensor events update automatically every few seconds. Use **Test buzzer** to queue a short buzzer pulse for the node's next check-in.
2. Optionally enter a **site or patrol sector** (for example, `Demo - Logging road`) in the audio form.
3. Drop an audio recording onto the drop zone, use **Choose file**, or click one of the sample recording chips (**Gunshot**, **Chainsaw**, **Vehicle**, **Forest ambience**).
4. Click **Analyze recording**. The result panel shows the risk summary, audio player, waveform with highlighted event windows, detected events, and raised alerts.
5. In the **Alert feed**, click **Acknowledge** once an alert has been reviewed. Field-node alerts carry a **Field node** label and a **View node** shortcut. Switch between **Open** and **All** to see open versus acknowledged alerts. The stat cards, field-node panel, and **Recent recordings** table refresh as analyses, field events, and acknowledgements arrive. Reopening an alert (`{"status":"unacknowledged"}`) is currently available through the API, not the dashboard.
6. Click a file name in **Recent recordings** to reopen a saved analysis, including its events, alerts, waveform, and audio.

Recordings, field telemetry, and the SQLite database stay on this machine under `data/` by default. There is no cloud upload and no external alert delivery. Field nodes talk to the laptop over the local WiFi network only.

## ESP8266 field node (laptop hardware add-on)

The laptop build supports this hardware kit:

- NodeMCU ESP8266 CH340 WiFi development board
- LM393 sound detection sensor module
- u-blox NEO-6M GPS module with EEPROM
- 3.5–5.5 V active buzzer module
- NodeMCU ESP8266 serial port baseboard

**Default wiring:** LM393 `DO → D6`, `AO → A0`, `VCC → 3V3`, `GND → GND`; NEO-6M `TX → D1`, `RX → D2` (optional), `VCC → 3V3`, `GND → GND`; buzzer module `I/O → D5`, `VCC → 5 V rail`, `GND → GND`.

Quick steps:

```powershell
# 1) Copy and edit WiFi / laptop LAN address / site name
Copy-Item firmware\esp8266_sound_node\config.example.h firmware\esp8266_sound_node\acoustic_config.h
notepad firmware\esp8266_sound_node\acoustic_config.h

# 2) Compile for NodeMCU 1.0 (ESP-12E) and flash (replace COMx)
arduino-cli compile --fqbn esp8266:esp8266:nodemcuv2 firmware\esp8266_sound_node
arduino-cli upload -p COMx --fqbn esp8266:esp8266:nodemcuv2 firmware\esp8266_sound_node

# 3) Optional: test the laptop pipeline without hardware
.\.venv\Scripts\python.exe scripts\simulate_esp8266.py --device-id esp8266-demo01
```

- The firmware uses the ESP8266 Arduino core only (no extra libraries). `acoustic_config.h` is git-ignored.
- Firmware: [`firmware/esp8266_sound_node/esp8266_sound_node.ino`](firmware/esp8266_sound_node/esp8266_sound_node.ino)
- Full wiring, calibration, flashing, API, and troubleshooting guide: [`docs/ESP8266.md`](docs/ESP8266.md)
- The LM393 is a loudness/threshold sensor, not a chainsaw/gunshot classifier; its events are generic `medium` field alerts for human review.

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
| `GET` | `/api/alerts?limit=30&status=unacknowledged&source=audio\|field` | Unified alerts, newest first; optional status and source filters |
| `PATCH` | `/api/alerts/{id}` | Body `{"status": "acknowledged"}` or `{"status": "unacknowledged"}` |
| `GET` | `/api/stats` | Totals for analyses, alerts, open alerts, critical alerts, and events (audio + field combined) |
| `POST` | `/api/esp/telemetry` | ESP8266 heartbeat/state; queues `buzzer_ms` in the response when requested |
| `POST` | `/api/esp/events` | ESP8266 loud-sound event; creates a field event and unified alert |
| `GET` | `/api/esp/devices` | Known field nodes with online/offline state, sound, GPS, and health |
| `GET` | `/api/esp/devices/{id}` | One field node |
| `POST` | `/api/esp/devices/{id}/buzzer` | Queue a buzzer pulse: `{"duration_ms": 1000}` |
| `GET` | `/api/esp/events?limit=30&device_id=...` | Recent field sensor events with nested alerts |

The UI is served at `/` and static assets at `/static/*`; demo audio is served at `/demo/*`. Upload errors return JSON `detail` messages with 400, 413, 500, or 503 status codes.

## How detection works

1. **Decode:** `soundfile` reads the file, channels are averaged to mono, and `scipy.signal.resample_poly` converts it to 16 kHz. A 160-bucket normalized peak envelope is saved for the dashboard waveform. Validation rejects unsupported extensions, empty/corrupt files, and recordings over the duration limit.
2. **Score:** YAMNet runs on 0.96-second patches with a 0.48-second hop, producing 521 class scores per frame. Recordings shorter than 0.96 s are zero-padded for inference. Frame windows are clipped to the actual recording duration.
3. **Group and merge:** For each category and frame, the highest-scoring class in that category is used. Frames at or above the category's event threshold are active; Active frames are merged into one event when the uncovered gap between their time windows is at most 0.25 s. An event's confidence is the highest frame score in the run, and its label is the class that scored highest at that peak frame.
4. **Alert:** An event raises an alert when its confidence reaches the category's alert threshold and alerts are enabled for that category.
5. **Summarize:** Overall risk is the highest severity among alerting events. If there are events but no alerts, risk is `low`; with no events it is `none`. `risk_score` is the highest alert confidence (or highest event confidence when there are no alerts). Human-voice events never alert.

### Starting thresholds

All values live in `app/config.py` and are returned by `/api/health`. They are **heuristic starting points**, not locally calibrated values.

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
| `ACOUSTIC_FIELD_OFFLINE_S` | `30` | Seconds without ESP8266 telemetry before a field node shows offline |
| `ACOUSTIC_FIELD_BUZZER_MAX_MS` | `5000` | Maximum queued buzzer pulse duration |

To reset all local history, stop the server and delete the `data/` directory (the app recreates it on the next start). This also removes field nodes, field events, and queued buzzer commands.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Current suite: **49 passed, 1 warning** (a third-party Starlette deprecation notice from `fastapi.testclient`). Coverage includes audio decoding/validation/resampling, peak envelopes, category mapping and class-map validation, frame merging/threshold/risk logic, API upload/history/alert/stats/error paths, real-model end-to-end checks against all four demo clips, and ESP8266 telemetry/events/GPS normalization/buzzer queue/offline/unified-alert tests. Integration tests skip automatically if the model files are absent. Set `ACOUSTIC_*` environment variables only if needed; tests use temporary data directories.

## Project structure

```text
app/
  __init__.py          package version
  audio.py             decode, mono/resample, limits, waveform peaks
  cli.py               offline batch CLI
  config.py            settings, categories, thresholds, demo metadata, model hashes
  detector.py          YAMNet ONNX session, event merging, risk summary, alert text
  field.py             ESP8266 GPS normalization and field-event alert helpers
  main.py              FastAPI app factory, routes, static/demo serving
  schemas.py           Pydantic API models
  storage.py           SQLite schema and CRUD (audio + field nodes/events/alerts)
  static/
    index.html         dashboard markup (audio + field node panel)
    styles.css         dark responsive styling
    app.js             dashboard logic (no framework or build step)
    demo/              four demo WAV files
firmware/
  esp8266_sound_node/
    esp8266_sound_node.ino   NodeMCU firmware: LM393, NEO-6M GPS, buzzer, WiFi API
    config.example.h         editable WiFi/URL/pins/timing template
docs/
  ESP8266.md           wiring, flashing, calibration, API, troubleshooting
models/                downloaded YAMNet files (git-ignored)
samples/               copies of demo WAVs + ATTRIBUTION.md
scripts/
  download_model.py    downloads and SHA-256-verifies model files
  simulate_esp8266.py  no-hardware ESP8266 telemetry/event simulator (stdlib only)
tests/                 pytest suite (fakes for API tests, real model for integration)
data/                  runtime database and uploads (git-ignored, created on first run)
requirements.txt       runtime dependencies
requirements-dev.txt   test dependencies
.env.example           optional environment overrides
```

## Limitations and safety

- **Not field-validated.** YAMNet is trained on AudioSet general audio; there is no rainforest-specific training or evaluation here, no accuracy/precision/recall figures, and no claim of fitness for enforcement. Validate on local recordings before relying on it.
- **Domain mismatch is visible in the demos.** The gunshot demo is classified as Fireworks; real distant, suppressed, or forest-reflected gunshots may be missed or mislabeled. Fireworks, firecrackers, backfires, hammering, and other blasts can trigger critical alerts.
- **False positives and misses are expected.** The chainsaw demo also raises a vehicle alert, and low chainsaw thresholds are a deliberate trade-off to surface weak signals. Engines, machinery, music, and other sounds can trigger similar alerts. Keep human review in the loop and tune thresholds against labeled local clips.
- **Coarse localization.** Events are built from overlapping 0.96 s windows, so boundaries are approximate and overlapping categories can describe the same sound. There is no direction, distance, or species identification.
- **Audio analysis is upload/CLI-based.** YAMNet still runs on uploaded clips or CLI input; there is no live audio streaming into YAMNet. The ESP8266 adds live *loudness-threshold* field events, not continuous audio classification. Maximum 5 minutes per file by default.
- **ESP8266 field events are generic.** The LM393 sensor cannot identify chainsaws, gunshots, or voices; it only reports that sound crossed a locally set threshold or analog envelope. Its field alerts are `medium` severity and require human review. WiFi outages can drop an event that already beeped locally; there is no store-and-forward queue.
- **GPS is approximate.** NEO-6M fixes drift under canopy or indoors, and placement/orientation of the antenna matters. Treat coordinates as a search area, not evidence.
- **Local single-user tool.** No authentication, roles, TLS, rate limiting, or multi-user concurrency controls. The ESP8266 endpoints are likewise unauthenticated. Do not expose the server to a public network as-is; keep it on a trusted local network. Uploads, field telemetry, and the database are stored unencrypted under `data/` and kept until you delete them; there is no delete/retention API.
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
