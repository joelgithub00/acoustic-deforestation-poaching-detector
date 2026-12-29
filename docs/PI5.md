# Raspberry Pi 5 deployment

The same FastAPI dashboard and YAMNet pipeline from the desktop/laptop `v1` runs headless on a Raspberry Pi 5. Tested on:

- **Hardware:** Raspberry Pi 5 Model B Rev 1.0, 4 GB RAM, 4 cores, 58 GB microSD
- **OS:** Debian GNU/Linux 13 (trixie), 64-bit (`aarch64`)
- **Python:** 3.13.5
- **Runtime:** ONNX Runtime 1.32.0 (`CPUExecutionProvider`), NumPy 2.5.5, SciPy 1.18.1, SoundFile 0.14.0
- **Model:** YAMNet ONNX (~16 MB with class map)

All Python dependencies install from prebuilt wheels on 64-bit Raspberry Pi OS/Debian 13; no compilation is required.

## Install

```bash
git clone https://github.com/joelgithub00/acoustic-deforestation-poaching-detector.git
cd acoustic-deforestation-poaching-detector
# optional: checkout the Pi 5 branch once merged, or stay on the tested tag:
# git checkout pi5
bash scripts/install_pi5.sh
```

The script:

1. Creates `.venv` and installs `requirements.txt`
2. Downloads and SHA-256-verifies the YAMNet model into `models/`
3. Installs and starts `/etc/systemd/system/acoustic-sentinel.service`
4. Binds Uvicorn to `0.0.0.0:8000` with `ACOUSTIC_INFERENCE_THREADS=4`

Run as your normal user (for example `joeunix`); the script calls `sudo` only for the systemd steps. To install dependencies/model without touching systemd, use `bash scripts/install_pi5.sh --skip-systemd`.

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
| `GET /api/health` | Engine/model status, limits, thresholds, demo clips |
| `GET /api/stats` | Analyses, alerts, open alerts, critical alerts, events |
| `GET /api/analyses` | Recent analyses with events, alerts, waveform |
| `GET /api/alerts?limit=30&status=unacknowledged` | Alert feed |
| `PATCH /api/alerts/{id}` | Acknowledge/unacknowledge an alert |

## Where the Pi stores data

Everything stays on the Pi:

```text
~/acoustic-deforestation-poaching-detector/data/detector.db   SQLite database
~/acoustic-deforestation-poaching-detector/data/uploads/     Uploaded / demo audio files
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

- `pytest -q`: **38 passed, 1 warning** in 2.43 s (real YAMNet integration tests included)
- Uploading the 2.8 s gunshot demo from the laptop to `http://192.168.137.33:8000/api/analyses`:
  - Upload + inference + SQLite save round trip: **~0.10 s**
  - Result: **critical**, 69% peak confidence, one alert (`Possible gunshot or explosive`, YAMNet label `Fireworks`)
- Chainsaw CLI demo: **high**, 3 alerts, peak 79% (vehicle) / 42% and 36% (chainsaw)

## Notes and limitations

- **No live microphone capture yet.** The dashboard accepts uploads and the four bundled demo clips. The test unit had playback ALSA devices only (`/dev/snd/pcmC*D0p`), no capture device; add a USB microphone and a capture path before using it as a continuous listening post.
- **Keep it on a trusted network.** The service listens on `0.0.0.0:8000` and has no authentication, matching the desktop v1 security model. Use a private LAN or Tailscale; do not port-forward it to the internet.
- **Same honest detection caveats as v1.** YAMNet is a general AudioSet classifier, not a field-validated poaching/logging detector. The demo clips are public recordings; every alert needs human review.
