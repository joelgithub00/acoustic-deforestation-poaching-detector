# Raspberry Pi 5 deployment

The same FastAPI dashboard and YAMNet pipeline from the desktop/laptop `v1` runs headless on a Raspberry Pi 5, with optional **Official Raspberry Pi AI Camera (Sony IMX500)** vision. Tested on:

- **Hardware:** Raspberry Pi 5 Model B Rev 1.0, 4 GB RAM, 4 cores, 58 GB microSD
- **OS:** Debian GNU/Linux 13 (trixie), 64-bit (`aarch64`)
- **Python:** 3.13.5
- **Runtime:** ONNX Runtime 1.32.0 (`CPUExecutionProvider`), NumPy 2.5.5, SciPy 1.18.1, SoundFile 0.14.0
- **Audio model:** YAMNet ONNX (~16 MB with class map)
- **Vision stack:** `imx500-all`, `python3-opencv`, `python3-picamera2` (installed by apt); on-camera network `imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk` (SSD MobileNetV2 FPNLite 320x320, COCO)

All Python dependencies install from prebuilt wheels on 64-bit Raspberry Pi OS/Debian 13; no compilation is required. The AI Camera runtime comes from Raspberry Pi OS apt packages and uses system OpenCV/Picamera2 from `/usr/lib/python3/dist-packages`.

## Install

```bash
git clone https://github.com/joelgithub00/acoustic-deforestation-poaching-detector.git
cd acoustic-deforestation-poaching-detector
# optional: checkout the Pi 5 branch once merged, or stay on the tested tag:
# git checkout pi5
bash scripts/install_pi5.sh
```

The script:

1. Installs missing Raspberry Pi AI Camera apt packages (`imx500-all`, `python3-opencv`); skip if already installed
2. Creates `.venv` and installs `requirements.txt`
3. Downloads and SHA-256-verifies the YAMNet model into `models/`
4. Installs and starts `/etc/systemd/system/acoustic-sentinel.service` (with `SupplementaryGroups=video` for camera access)
5. Binds Uvicorn to `0.0.0.0:8000` with `ACOUSTIC_INFERENCE_THREADS=4`

Run as your normal user (for example `joeunix`); the script calls `sudo` for apt and the systemd steps. To install dependencies/model without touching systemd, use `bash scripts/install_pi5.sh --skip-systemd`.

Optional overrides:

```bash
PORT=8080 ACOUSTIC_INFERENCE_THREADS=4 bash scripts/install_pi5.sh
```

## Open the dashboard from your laptop

Use any address that reaches the Pi:

- Direct Ethernet / USB gadget: `http://192.168.137.33:8000`
- Same Wi-Fi/LAN: `http://<pi-lan-ip>:8000` (on the test unit: `http://10.116.207.173:8000`)
- Tailscale: `http://<pi-tailscale-ip>:8000` (on the test unit: `http://100.103.23.32:8000`)

From the laptop, `http://192.168.137.33:8000` works while the Pi is connected by Ethernet (laptop side `192.168.137.1`). Confirm with:

```powershell
Invoke-RestMethod http://192.168.137.33:8000/api/health
Invoke-RestMethod http://192.168.137.33:8000/api/stats
```

Interactive API documentation is at `http://<pi-ip>:8000/docs`.

The dashboard itself shows the Pi's data: recent recordings table, alert feed, event timelines, stats cards, and audio playback in your browser (the Pi needs no speaker). The API exposes the same data:

| Endpoint | What it returns |
| --- | --- |
| `GET /api/health` | Audio engine/model status, limits, thresholds, demo clips, and a `vision` block for the AI Camera |
| `GET /api/stats` | Audio analyses, combined alerts/open alerts/critical alerts, and combined events/detections |
| `GET /api/analyses` | Recent analyses with events, alerts, waveform |
| `GET /api/alerts?limit=30&status=unacknowledged&source=vision` | Unified audio + visual alert feed; optional status and `audio`/`vision` source filters |
| `PATCH /api/alerts/{id}` | Acknowledge/unacknowledge an audio or visual alert |
| `GET /api/vision/status` | IMX500 camera availability, model, threshold, visual categories, and setup hints |
| `POST /api/vision/capture` | Optional form field `site`; capture + detect on the IMX500, save snapshot, return observation with detections and alerts |
| `GET /api/vision/observations?limit=20` | Recent camera observations with detections and alerts |
| `GET /api/vision/observations/{id}` | One camera observation |
| `GET /api/vision/observations/{id}/image` | Saved JPEG snapshot |

## Official Raspberry Pi AI Camera (Sony IMX500)

### What it does

The **AI camera** panel on the dashboard uses Picamera2's `IMX500` device API. A scan opens the camera for one request, takes the ISP main-stream JPEG, and reads the detection tensors produced by the IMX500's on-camera neural accelerator. The default model is the official Raspberry Pi `imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk` (SSD MobileNetV2 FPNLite 320x320, COCO object classes). Vision inference does **not** use the Pi CPU's ONNX Runtime session.

Detections are grouped in `app/vision.py`:

| Visual category | Severity | Alert? | COCO examples |
| --- | --- | --- | --- |
| Person | high | Yes, ≥ 55% | `person` |
| Vehicle | medium | Yes, ≥ 55% | `car`, `truck`, `bus`, `motorcycle`, `bicycle`, `boat`, `train`, `airplane` |
| Animal | low | No, context only | `elephant`, `bear`, `bird`, `dog`, `cow`, etc. |
| Equipment / carried item | low | No, context only | `backpack`, `handbag`, `suitcase`, `knife`, `scissors`, `baseball bat` |
| Other object | low | No, context only | any other COCO class |

Raw detections below `ACOUSTIC_VISION_THRESHOLD` (default `0.5`) are dropped before grouping. Each alerting category creates one summarized visual alert per snapshot (for example, two people become one person alert with the highest-confidence label and `2 people` in the message). Visual alerts are stored in `vision_alerts`, merged into `/api/alerts` with `source: "vision"`, and can be acknowledged like audio alerts. Snapshots and metadata are stored under `data/vision/` and in the `vision_observations` / `vision_alerts` SQLite tables.

### Connect the camera

The Pi 5 does not detect CSI cameras plugged in while it is running, and the IMX500 needs its boot-time camera detection:

1. Shut the Pi down and remove power.
2. Connect the Official Raspberry Pi AI Camera ribbon cable to a Pi 5 `CAM/DISP` connector (CAM/DISP 0 is a good default). Seat both ends firmly and check the metal contacts orientation.
3. Power on the Pi and check that the camera is detected:

   ```bash
   rpicam-hello --list-cameras
   ```

   A working connection should list an `imx500` camera (for example `imx500 [4056x3040]`). If it says `No cameras available!`, power off and reseat the ribbon cable at both ends, try the other `CAM/DISP` port, and boot again.
4. Restart the dashboard service (or simply boot the Pi with the camera already attached):

   ```bash
   sudo systemctl restart acoustic-sentinel.service
   curl -s http://127.0.0.1:8000/api/health | python3 -m json.tool | grep -A12 '"vision"'
   ```

The camera must remain connected for the service to report **IMX500 ready**. No camera changes the service behavior for audio: `/api/health` stays `status: "ok"` with `model_available: true`, while `vision.available` is `false` and `vision.error`/`vision.hint` explain what is missing.

### Camera-related settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `ACOUSTIC_VISION_ENABLED` | `1` | Set `0`/`false` to disable camera probing and capture |
| `ACOUSTIC_VISION_MODEL` | `/usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk` | IMX500 object-detection RPK |
| `ACOUSTIC_VISION_THRESHOLD` | `0.5` | Minimum raw detector confidence |
| `ACOUSTIC_VISION_DIR` | `<ACOUSTIC_DATA_DIR>/vision` | Snapshot storage directory |

To set an override in the systemd unit, create a drop-in:

```bash
sudo systemctl edit acoustic-sentinel.service
# [Service]
# Environment=ACOUSTIC_VISION_THRESHOLD=0.6
sudo systemctl restart acoustic-sentinel.service
```

### Vision troubleshooting

- **`vision.available: false` — "No Sony IMX500 AI Camera detected"**: camera not seen at boot, ribbon cable not seated, or wrong CSI port. Power off, reseat, boot, and run `rpicam-hello --list-cameras`.
- **`vision.available: false` — Picamera2/OpenCV import error**: run `bash scripts/install_pi5.sh` (or `sudo apt install imx500-all python3-opencv`), then restart the service.
- **Capture returns HTTP 503**: camera missing or not ready. Check `/api/vision/status` and `journalctl -u acoustic-sentinel.service -f`.
- **No detections in a snapshot**: the scene may contain no COCO objects above threshold, or objects are too small/dark/blurred. Try better lighting/closer framing; tune `ACOUSTIC_VISION_THRESHOLD` carefully.

## Where the Pi stores data

Everything stays on the Pi:

```text
~/acoustic-deforestation-poaching-detector/data/detector.db   SQLite database (audio + vision tables)
~/acoustic-deforestation-poaching-detector/data/uploads/     Uploaded / demo audio files
~/acoustic-deforestation-poaching-detector/data/vision/      AI Camera JPEG snapshots
```

Inspect from SSH:

```bash
cd ~/acoustic-deforestation-poaching-detector
ls -lh data data/uploads
.venv/bin/python - <<'PY'
import sqlite3
con = sqlite3.connect("data/detector.db")
for row in con.execute(
    "SELECT id, filename, site, risk_level, created_at FROM analyses ORDER BY created_at DESC LIMIT 10"
):
    print(" | ".join(str(x) for x in row))
PY
```

## Service management

```bash
systemctl status acoustic-sentinel.service
sudo systemctl restart acoustic-sentinel.service
sudo systemctl stop acoustic-sentinel.service
journalctl -u acoustic-sentinel.service -f
```

To apply updated code on the Pi:

```bash
cd ~/acoustic-deforestation-poaching-detector
git pull
sudo systemctl restart acoustic-sentinel.service
```

## Verified results on the test Pi 5

- `pytest -q`: **43 passed, 1 warning in 3.33 s** (real YAMNet integration tests plus fake-vision API tests; hardware camera verification pending physical connection)
- Uploading the 2.8 s gunshot demo from the laptop to `http://192.168.137.33:8000/api/analyses`:
  - Upload + inference + SQLite save round trip: **~0.10 s**
  - Result: **critical**, 69% peak confidence, one alert (`Possible gunshot or explosive`, YAMNet label `Fireworks`)
- Chainsaw CLI demo: **high**, 3 alerts, peak 79% (vehicle) / 42% and 36% (chainsaw)
- AI Camera integration: Picamera2 + IMX500 import confirmed inside `.venv` with system OpenCV; `/api/health` reports `status: "ok"` for audio while `vision.available: false` with a clear "No Sony IMX500 AI Camera detected" hint. `/api/vision/capture` returns HTTP 503 with that hint, the dashboard loads with the offline camera panel, and the systemd unit includes `SupplementaryGroups=video`. Live snapshot/detection verification is the next step after connecting the camera and rebooting.
- Data paths remain under `~/acoustic-deforestation-poaching-detector/data/`; deleting that directory resets audio and vision history.

## Notes and limitations

- **No live microphone capture yet.** The dashboard accepts uploads and the four bundled demo clips. The test unit had playback ALSA devices only (`/dev/snd/pcmC*D0p`), no capture device; add a USB microphone and a capture path before using it as a continuous listening post.
- **AI Camera is on-demand, not continuous.** Each click captures one snapshot and runs one object-detection inference on the IMX500. There is no motion-triggered recording, video stream, or background camera loop yet. The camera must be connected before boot; Pi 5 does not hot-plug CSI cameras.
- **AI Camera detections are general-purpose COCO classes.** Person/vehicle alerts can be triggered by rangers, researchers, or public-road traffic; animals, backpacks, and knives are context only and are not proof of poaching. Validate framing, lighting, and thresholds in the field. Live-camera behavior was not yet verified on the test unit because the camera was not connected when the software was completed.
- **Keep it on a trusted network.** The service listens on `0.0.0.0:8000` and has no authentication, matching the desktop v1 security model. Use a private LAN or Tailscale; do not port-forward it to the internet.
- **Snapshots and alerts stay local.** Camera JPEGs are stored unencrypted in `data/vision/` and there is no retention/delete API yet. Visual alerts appear in the same local dashboard/API as audio alerts.
- **Same honest detection caveats as v1.** YAMNet is a general AudioSet classifier, not a field-validated poaching/logging detector. The demo clips are public recordings; every alert needs human review.
