"""FastAPI application for the acoustic deforestation and poaching detector."""

from __future__ import annotations

import logging
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .audio import AudioError, load_audio, validate_extension
from .config import (
    CATEGORIES,
    DEMO_CLIPS,
    MEDIA_TYPES,
    SUPPORTED_EXTENSIONS,
    Settings,
    risk_copy,
)
from .detector import Detector, DetectorError, YamnetDetector, describe_alert
from .field import (
    FIELD_ALERT_SEVERITY,
    build_field_alert,
    field_event_message,
    normalize_field_gps,
)
from .schemas import (
    AlertOut,
    AlertUpdate,
    AnalysisOut,
    CategoryOut,
    DemoClipOut,
    FieldBuzzerAck,
    FieldBuzzerRequest,
    FieldDeviceOut,
    FieldEventIn,
    FieldEventOut,
    FieldTelemetryAck,
    FieldTelemetryIn,
    HealthOut,
    LimitsOut,
    StatsOut,
)
from .storage import Storage

logger = logging.getLogger("acoustic_sentinel")

DESCRIPTION = (
    "Local prototype that screens audio recordings for chainsaw, gunshot-like, "
    "vehicle, and human-activity signatures using YAMNet. Alerts are decision "
    "support only and require human verification."
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def clean_filename(raw_name: str | None) -> tuple[str, str]:
    """Return (display_filename, extension) or raise AudioError for unsupported types."""
    base = Path((raw_name or "recording").replace("\\", "/")).name
    extension = validate_extension(base)
    suffix = Path(base).suffix
    stem = base[: -len(suffix)] if suffix else base
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")[:80] or "recording"
    return f"{stem}{suffix}", extension


def clean_site(raw_site: str | None) -> str:
    site = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_site or "")
    site = re.sub(r"\s+", " ", site).strip()
    return site[:80] or "Unassigned site"


def clean_optional_site(raw_site: str | None) -> str | None:
    if raw_site is None or not raw_site.strip():
        return None
    return clean_site(raw_site)


def now_values() -> tuple[str, float]:
    current = datetime.now(timezone.utc)
    return (
        current.isoformat(timespec="seconds").replace("+00:00", "Z"),
        current.timestamp(),
    )


def with_risk_copy(analysis: dict[str, Any]) -> AnalysisOut:
    copy = risk_copy(analysis.get("risk_level", "none"))
    payload = dict(analysis)
    payload["risk_label"] = copy["label"]
    payload["risk_summary"] = copy["summary"]
    return AnalysisOut.model_validate(payload)


def create_app(settings: Settings | None = None, detector: Detector | None = None) -> FastAPI:
    app_settings = settings or Settings.from_env()
    app_settings.ensure_directories()
    storage = Storage(app_settings.db_path)
    storage.init()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        active_detector: Detector | None = detector
        model_error: str | None = None
        if active_detector is None:
            try:
                active_detector = YamnetDetector(
                    app_settings.model_path,
                    app_settings.class_map_path,
                    inference_threads=app_settings.inference_threads,
                )
            except Exception as exc:  # surface a degraded state instead of crashing the UI
                model_error = str(exc)
                logger.warning("Detector model unavailable: %s", model_error)
        application.state.detector = active_detector
        application.state.model_error = model_error
        application.state.storage = storage
        application.state.settings = app_settings
        yield

    app = FastAPI(
        title="Acoustic Deforestation & Poaching Detector",
        description=DESCRIPTION,
        version=__version__,
        lifespan=lifespan,
    )
    app.state.detector = detector
    app.state.model_error = None
    app.state.storage = storage
    app.state.settings = app_settings

    static_dir = app_settings.static_dir
    demo_dir = static_dir / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    app.mount("/demo", StaticFiles(directory=str(demo_dir)), name="demo")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health", response_model=HealthOut)
    def health(request: Request) -> HealthOut:
        active_detector: Detector | None = request.app.state.detector
        model_info: dict[str, Any] = {}
        if active_detector is not None:
            try:
                model_info = active_detector.info()
            except Exception:
                logger.exception("Failed to read detector info")
        return HealthOut(
            status="ok" if active_detector is not None else "degraded",
            model_available=active_detector is not None,
            model_error=request.app.state.model_error,
            model_info=model_info,
            categories=[CategoryOut.model_validate(spec.public_dict()) for spec in CATEGORIES],
            limits=LimitsOut(
                max_upload_mb=app_settings.max_upload_mb,
                max_duration_s=app_settings.max_duration_s,
                supported_extensions=list(SUPPORTED_EXTENSIONS),
                target_sample_rate_hz=app_settings.target_sample_rate,
            ),
            demo_clips=[DemoClipOut.model_validate(clip) for clip in DEMO_CLIPS],
        )

    @app.post("/api/analyses", response_model=AnalysisOut, status_code=201)
    def create_analysis(
        request: Request,
        file: UploadFile = File(...),
        site: str = Form(default=""),
    ) -> AnalysisOut:
        active_settings: Settings = request.app.state.settings
        active_storage: Storage = request.app.state.storage
        active_detector: Detector | None = request.app.state.detector
        if active_detector is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "The detector model is not loaded. Run `python scripts/download_model.py` "
                    "and restart the server."
                ),
            )

        try:
            filename, extension = clean_filename(file.filename)
        except AudioError as exc:
            file.file.close()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        clean_site_name = clean_site(site)

        try:
            data = file.file.read(active_settings.max_upload_bytes + 1)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Could not read the uploaded file.") from exc
        finally:
            file.file.close()

        if len(data) > active_settings.max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File is too large. The limit is {active_settings.max_upload_mb} MB.",
            )
        if not data:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")

        analysis_id = uuid.uuid4().hex[:12]
        stored_filename = f"{analysis_id}{extension}"
        stored_path = active_settings.upload_dir / stored_filename
        stored_path.write_bytes(data)

        try:
            decoded = load_audio(
                stored_path,
                target_sr=active_settings.target_sample_rate,
                max_duration_s=active_settings.max_duration_s,
            )
        except AudioError as exc:
            stored_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            logger.exception("Unexpected error while decoding upload")
            raise HTTPException(status_code=400, detail="Could not decode the uploaded audio.") from exc

        try:
            result = active_detector.analyze(decoded.samples, decoded.duration_s)
        except DetectorError as exc:
            stored_path.unlink(missing_ok=True)
            logger.error("Detector failure: %s", exc)
            raise HTTPException(
                status_code=500, detail="The detector could not analyze this recording."
            ) from exc
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            logger.exception("Unexpected detector failure")
            raise HTTPException(
                status_code=500, detail="The detector could not analyze this recording."
            ) from exc

        created_at = utc_now_iso()
        events_payload: list[dict[str, Any]] = []
        alerts_payload: list[dict[str, Any]] = []

        for index, event in enumerate(result.events, start=1):
            events_payload.append(event.to_dict(f"{analysis_id}-e{index:02d}"))
            if event.alert:
                title, message = describe_alert(event)
                alerts_payload.append(
                    {
                        "id": f"{analysis_id}-a{len(alerts_payload) + 1:02d}",
                        "analysis_id": analysis_id,
                        "category": event.category,
                        "category_label": event.category_label,
                        "label": event.label,
                        "severity": event.severity,
                        "title": title,
                        "message": message,
                        "start_s": event.start_s,
                        "end_s": event.end_s,
                        "confidence": event.confidence,
                        "status": "unacknowledged",
                        "created_at": created_at,
                        "acknowledged_at": None,
                    }
                )

        try:
            model_info = active_detector.info()
        except Exception:
            model_info = {"name": getattr(active_detector, "model_name", "YAMNet")}

        analysis = {
            "id": analysis_id,
            "filename": filename,
            "stored_filename": stored_filename,
            "site": clean_site_name,
            "created_at": created_at,
            "duration_s": round(decoded.duration_s, 3),
            "sample_rate_hz": decoded.original_sample_rate,
            "channels": decoded.original_channels,
            "risk_level": result.risk_level,
            "risk_score": round(float(result.risk_score), 4),
            "alert_count": len(alerts_payload),
            "event_count": len(events_payload),
        }
        try:
            active_storage.save_analysis(
                analysis=analysis,
                events=events_payload,
                alerts=alerts_payload,
                waveform=decoded.peaks,
                metadata={"model_info": model_info},
            )
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            logger.exception("Failed to persist analysis")
            raise HTTPException(status_code=500, detail="Could not save the analysis.") from exc

        saved = active_storage.get_analysis(analysis_id)
        if saved is None:
            raise HTTPException(status_code=500, detail="Could not load the saved analysis.")
        return with_risk_copy(saved)

    @app.get("/api/analyses", response_model=list[AnalysisOut])
    def list_analyses(
        request: Request, limit: int = Query(default=20, ge=1, le=100)
    ) -> list[AnalysisOut]:
        rows = request.app.state.storage.list_analyses(limit=limit)
        return [with_risk_copy(row) for row in rows]

    @app.get("/api/analyses/{analysis_id}", response_model=AnalysisOut)
    def get_analysis(request: Request, analysis_id: str) -> AnalysisOut:
        row = request.app.state.storage.get_analysis(analysis_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Analysis not found.")
        return with_risk_copy(row)

    @app.get("/api/analyses/{analysis_id}/audio", include_in_schema=False)
    def get_analysis_audio(request: Request, analysis_id: str) -> FileResponse:
        row = request.app.state.storage.get_analysis(analysis_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Analysis not found.")
        upload_dir: Path = request.app.state.settings.upload_dir
        stored_name = Path(str(row.get("stored_filename", ""))).name
        audio_path = upload_dir / stored_name
        if not stored_name or not audio_path.is_file():
            raise HTTPException(status_code=404, detail="Audio file not found.")
        media_type = MEDIA_TYPES.get(audio_path.suffix.lower(), "application/octet-stream")
        return FileResponse(audio_path, media_type=media_type)

    # --------------------------------------------------------- ESP8266 field node
    @app.post("/api/esp/telemetry", response_model=FieldTelemetryAck)
    def field_telemetry(request: Request, payload: FieldTelemetryIn) -> FieldTelemetryAck:
        active_settings: Settings = request.app.state.settings
        active_storage: Storage = request.app.state.storage
        now_iso, now_epoch = now_values()
        gps = normalize_field_gps(payload.gps)
        site = clean_optional_site(payload.site)
        active_storage.upsert_field_device(
            payload.model_dump(exclude={"gps", "site"}),
            gps=gps,
            site=site,
            now_iso=now_iso,
            now_epoch=now_epoch,
            offline_after_s=active_settings.field_offline_after_s,
        )
        command = active_storage.pop_field_command(payload.device_id, now_iso)
        return FieldTelemetryAck(
            device_id=payload.device_id,
            server_time=now_iso,
            buzzer_ms=command["duration_ms"] if command is not None else 0,
        )

    @app.post("/api/esp/events", response_model=FieldEventOut, status_code=201)
    def field_event(request: Request, payload: FieldEventIn) -> FieldEventOut:
        active_settings: Settings = request.app.state.settings
        active_storage: Storage = request.app.state.storage
        now_iso, now_epoch = now_values()
        gps = normalize_field_gps(payload.gps)
        site = clean_optional_site(payload.site)
        device = active_storage.upsert_field_device(
            payload.model_dump(exclude={"gps", "site", "kind", "peak_raw", "duration_ms"}),
            gps=gps,
            site=site,
            now_iso=now_iso,
            now_epoch=now_epoch,
            offline_after_s=active_settings.field_offline_after_s,
        )
        if payload.sound_percent is not None:
            sound_percent = float(payload.sound_percent)
        else:
            raw = int(payload.sound_raw or 0)
            sound_percent = round(min(100.0, max(0.0, raw / 1023.0 * 100.0)), 1)
        event_id = uuid.uuid4().hex[:12]
        title, message = field_event_message(
            device_id=payload.device_id,
            site=device["site"],
            sound_percent=sound_percent,
            peak_raw=payload.peak_raw,
            gps=gps,
        )
        event_payload = {
            "id": event_id,
            "device_id": payload.device_id,
            "site": device["site"],
            "created_at": now_iso,
            "kind": payload.kind,
            "severity": FIELD_ALERT_SEVERITY,
            "title": title,
            "message": message,
            "sound_raw": payload.sound_raw,
            "sound_percent": sound_percent,
            "threshold_percent": payload.threshold_percent,
            "peak_raw": payload.peak_raw,
            "duration_ms": payload.duration_ms,
            "gps": gps,
            "firmware_version": payload.firmware_version,
            "uptime_ms": payload.uptime_ms,
        }
        alert_payload = build_field_alert(
            event_id=event_id,
            device_id=payload.device_id,
            site=device["site"],
            sound_percent=sound_percent,
            peak_raw=payload.peak_raw,
            gps=gps,
            created_at=now_iso,
        )
        active_storage.save_field_event(event_payload, alert_payload)
        command = active_storage.pop_field_command(payload.device_id, now_iso)
        saved = active_storage.get_field_event(event_id)
        if saved is None:
            raise HTTPException(status_code=500, detail="Could not load the saved field event.")
        saved["buzzer_ms"] = command["duration_ms"] if command is not None else 0
        return FieldEventOut.model_validate(saved)

    @app.get("/api/esp/devices", response_model=list[FieldDeviceOut])
    def list_field_devices(request: Request) -> list[FieldDeviceOut]:
        active_settings: Settings = request.app.state.settings
        _, now_epoch = now_values()
        rows = request.app.state.storage.list_field_devices(
            now_epoch=now_epoch, offline_after_s=active_settings.field_offline_after_s
        )
        return [FieldDeviceOut.model_validate(row) for row in rows]

    @app.get("/api/esp/devices/{device_id}", response_model=FieldDeviceOut)
    def get_field_device(request: Request, device_id: str) -> FieldDeviceOut:
        active_settings: Settings = request.app.state.settings
        _, now_epoch = now_values()
        row = request.app.state.storage.get_field_device(
            device_id, now_epoch=now_epoch, offline_after_s=active_settings.field_offline_after_s
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Field node not found.")
        return FieldDeviceOut.model_validate(row)

    @app.post("/api/esp/devices/{device_id}/buzzer", response_model=FieldBuzzerAck, status_code=202)
    def queue_field_buzzer(
        request: Request, device_id: str, payload: FieldBuzzerRequest
    ) -> FieldBuzzerAck:
        active_settings: Settings = request.app.state.settings
        active_storage: Storage = request.app.state.storage
        now_iso, now_epoch = now_values()
        device = active_storage.get_field_device(
            device_id, now_epoch=now_epoch, offline_after_s=active_settings.field_offline_after_s
        )
        if device is None:
            raise HTTPException(status_code=404, detail="Field node not found.")
        duration_ms = max(100, min(int(payload.duration_ms), int(active_settings.field_buzzer_max_ms)))
        pending = active_storage.queue_field_command(device_id, "buzzer", duration_ms, now_iso)
        return FieldBuzzerAck(
            device_id=device_id, duration_ms=duration_ms, pending_commands=pending
        )

    @app.get("/api/esp/events", response_model=list[FieldEventOut])
    def list_field_events(
        request: Request,
        limit: int = Query(default=30, ge=1, le=100),
        device_id: str | None = Query(default=None, max_length=64),
    ) -> list[FieldEventOut]:
        rows = request.app.state.storage.list_field_events(limit=limit, device_id=device_id)
        return [FieldEventOut.model_validate(row) for row in rows]

    @app.get("/api/alerts", response_model=list[AlertOut])
    def list_alerts(
        request: Request,
        limit: int = Query(default=30, ge=1, le=100),
        status: str | None = Query(default=None, pattern="^(acknowledged|unacknowledged)$"),
        source: str | None = Query(default=None, pattern="^(audio|field)$"),
    ) -> list[AlertOut]:
        rows = request.app.state.storage.list_alerts(limit=limit, status=status, source=source)
        return [AlertOut.model_validate(row) for row in rows]

    @app.patch("/api/alerts/{alert_id}", response_model=AlertOut)
    def update_alert(request: Request, alert_id: str, payload: AlertUpdate) -> AlertOut:
        updated = request.app.state.storage.set_alert_status(
            alert_id, payload.status, utc_now_iso()
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Alert not found.")
        return AlertOut.model_validate(updated)

    @app.get("/api/stats", response_model=StatsOut)
    def stats(request: Request) -> StatsOut:
        return StatsOut.model_validate(request.app.state.storage.stats())

    return app


app = create_app()
