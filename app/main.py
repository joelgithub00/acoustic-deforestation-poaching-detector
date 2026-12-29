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
from .schemas import (
    AlertOut,
    AlertUpdate,
    AnalysisOut,
    CategoryOut,
    DemoClipOut,
    HealthOut,
    LimitsOut,
    StatsOut,
    VisionObservationOut,
    VisionStatusOut,
)
from .storage import Storage
from .vision import (
    Imx500VisionProvider,
    VisionCaptureError,
    VisionUnavailableError,
    analyze_visual_detections,
    vision_risk_copy,
)

logger = logging.getLogger("acoustic_sentinel")

DESCRIPTION = (
    "Local prototype that screens audio recordings for chainsaw, gunshot-like, "
    "vehicle, and human-activity signatures using YAMNet, and can add visual "
    "context with the Sony IMX500 AI Camera. Alerts are decision support only "
    "and require human verification."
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


def with_risk_copy(analysis: dict[str, Any]) -> AnalysisOut:
    copy = risk_copy(analysis.get("risk_level", "none"))
    payload = dict(analysis)
    payload["risk_label"] = copy["label"]
    payload["risk_summary"] = copy["summary"]
    return AnalysisOut.model_validate(payload)


def with_vision_risk_copy(observation: dict[str, Any]) -> VisionObservationOut:
    copy = vision_risk_copy(observation.get("risk_level", "none"))
    payload = dict(observation)
    payload["risk_label"] = copy["label"]
    payload["risk_summary"] = copy["summary"]
    return VisionObservationOut.model_validate(payload)


def create_app(
    settings: Settings | None = None,
    detector: Detector | None = None,
    vision_provider: Any | None = None,
) -> FastAPI:
    app_settings = settings or Settings.from_env()
    app_settings.ensure_directories()
    storage = Storage(app_settings.db_path)
    storage.init()
    if vision_provider is None:
        vision_provider = Imx500VisionProvider(
            app_settings.vision_model_path,
            threshold=app_settings.vision_threshold,
            enabled=app_settings.vision_enabled,
        )

    def vision_status_for(request: Request) -> VisionStatusOut:
        provider = getattr(request.app.state, "vision_provider", None)
        if provider is None:
            return VisionStatusOut(
                available=False,
                error="AI camera provider is not configured.",
            )
        try:
            raw = provider.status()
        except Exception as exc:
            logger.exception("AI camera status probe failed")
            return VisionStatusOut(
                available=False,
                error=f"AI camera status probe failed: {exc}",
            )
        try:
            return VisionStatusOut.model_validate(raw)
        except Exception as exc:
            logger.exception("AI camera returned an invalid status")
            return VisionStatusOut(
                available=False,
                error=f"AI camera returned an invalid status: {exc}",
            )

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
        application.state.vision_provider = vision_provider
        try:
            yield
        finally:
            close = getattr(vision_provider, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    logger.exception("Failed to close the AI camera provider")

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
    app.state.vision_provider = vision_provider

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
            vision=vision_status_for(request),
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

    @app.get("/api/vision/status", response_model=VisionStatusOut)
    def vision_status(request: Request) -> VisionStatusOut:
        return vision_status_for(request)

    @app.post("/api/vision/capture", response_model=VisionObservationOut, status_code=201)
    def create_vision_observation(
        request: Request,
        site: str = Form(default=""),
    ) -> VisionObservationOut:
        active_settings: Settings = request.app.state.settings
        active_storage: Storage = request.app.state.storage
        provider = getattr(request.app.state, "vision_provider", None)
        if provider is None:
            raise HTTPException(status_code=503, detail="AI camera provider is not configured.")
        clean_site_name = clean_site(site)
        try:
            capture = provider.capture()
        except VisionUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except VisionCaptureError as exc:
            logger.error("AI camera capture failed: %s", exc)
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Unexpected AI camera failure")
            raise HTTPException(
                status_code=500, detail="The AI camera could not capture a snapshot."
            ) from exc

        observation_id = uuid.uuid4().hex[:12]
        created_at = utc_now_iso()
        stored_filename = f"{observation_id}.jpg"
        result = analyze_visual_detections(
            capture.detections,
            observation_id=observation_id,
            created_at=created_at,
        )

        vision_dir = active_settings.vision_dir
        stored_path = vision_dir / stored_filename
        try:
            vision_dir.mkdir(parents=True, exist_ok=True)
            stored_path.write_bytes(capture.image_bytes)
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            logger.exception("Failed to store AI camera snapshot")
            raise HTTPException(
                status_code=500, detail="Could not save the camera snapshot."
            ) from exc

        model_info: dict[str, Any] = {
            "name": capture.model_label or capture.network_name,
            "model_label": capture.model_label,
            "network": capture.network_name,
            "backend": capture.backend,
            "camera_model": capture.camera_model,
            "threshold": active_settings.vision_threshold,
        }
        if isinstance(capture.metadata, dict):
            model_info.update(capture.metadata)

        observation = {
            "id": observation_id,
            "stored_filename": stored_filename,
            "site": clean_site_name,
            "created_at": created_at,
            "width": int(capture.width),
            "height": int(capture.height),
            "camera_model": capture.camera_model,
            "network_name": capture.network_name,
            "backend": capture.backend,
            "risk_level": result["risk_level"],
            "risk_score": round(float(result["risk_score"]), 4),
            "detection_count": len(result["detections"]),
            "alert_count": len(result["alerts"]),
        }
        try:
            active_storage.save_vision_observation(
                observation=observation,
                detections=result["detections"],
                alerts=result["alerts"],
                metadata={"model_info": model_info},
            )
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            logger.exception("Failed to persist AI camera observation")
            raise HTTPException(
                status_code=500, detail="Could not save the camera observation."
            ) from exc

        saved = active_storage.get_vision_observation(observation_id)
        if saved is None:
            raise HTTPException(status_code=500, detail="Could not load the saved snapshot.")
        return with_vision_risk_copy(saved)

    @app.get("/api/vision/observations", response_model=list[VisionObservationOut])
    def list_vision_observations(
        request: Request, limit: int = Query(default=20, ge=1, le=100)
    ) -> list[VisionObservationOut]:
        rows = request.app.state.storage.list_vision_observations(limit=limit)
        return [with_vision_risk_copy(row) for row in rows]

    @app.get("/api/vision/observations/{observation_id}", response_model=VisionObservationOut)
    def get_vision_observation(request: Request, observation_id: str) -> VisionObservationOut:
        row = request.app.state.storage.get_vision_observation(observation_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Camera observation not found.")
        return with_vision_risk_copy(row)

    @app.get("/api/vision/observations/{observation_id}/image", include_in_schema=False)
    def get_vision_image(request: Request, observation_id: str) -> FileResponse:
        row = request.app.state.storage.get_vision_observation(observation_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Camera observation not found.")
        vision_dir: Path = request.app.state.settings.vision_dir
        stored_name = Path(str(row.get("stored_filename", ""))).name
        image_path = vision_dir / stored_name
        if not stored_name or not image_path.is_file():
            raise HTTPException(status_code=404, detail="Camera snapshot file not found.")
        return FileResponse(image_path, media_type="image/jpeg")

    @app.get("/api/alerts", response_model=list[AlertOut])
    def list_alerts(
        request: Request,
        limit: int = Query(default=30, ge=1, le=100),
        status: str | None = Query(default=None, pattern="^(acknowledged|unacknowledged)$"),
        source: str | None = Query(default=None, pattern="^(audio|vision)$"),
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
