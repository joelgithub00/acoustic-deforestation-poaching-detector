"""Audio loading, validation, resampling, and waveform preview helpers."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from .config import SUPPORTED_EXTENSIONS

WAVEFORM_BUCKETS = 160


class AudioError(ValueError):
    """Raised when an uploaded file cannot be used as an audio recording."""


@dataclass
class DecodedAudio:
    samples: np.ndarray
    duration_s: float
    original_sample_rate: int
    original_channels: int
    target_sample_rate: int
    peaks: list[float]


def validate_extension(filename: str) -> str:
    """Return the lowercase extension if it is supported, otherwise raise AudioError."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(SUPPORTED_EXTENSIONS)
        raise AudioError(f"Unsupported file type '{ext or '(none)'}'. Supported types: {supported}.")
    return ext


def compute_waveform_peaks(samples: np.ndarray, buckets: int = WAVEFORM_BUCKETS) -> list[float]:
    """Return a fixed-length, normalized peak envelope for drawing a waveform."""
    data = np.abs(np.asarray(samples, dtype=np.float32).reshape(-1))
    if data.size == 0:
        return [0.0] * buckets

    edges = np.linspace(0, data.size, buckets + 1, dtype=np.int64)
    peaks: list[float] = []
    for start, end in zip(edges[:-1], edges[1:]):
        if end <= start:
            peaks.append(0.0)
        else:
            peaks.append(float(data[start:end].max()))

    peak = max(peaks)
    if peak > 0.0:
        peaks = [value / peak for value in peaks]
    return [round(value, 4) for value in peaks]


def load_audio(
    path: str | Path,
    target_sr: int = 16_000,
    max_duration_s: float = 300.0,
) -> DecodedAudio:
    """Decode an audio file to mono float32 at ``target_sr``.

    Raises:
        AudioError: for unsupported, empty, corrupt, or too-long recordings.
    """
    audio_path = Path(path)
    if not audio_path.is_file():
        raise AudioError("The audio file could not be found.")
    if audio_path.stat().st_size == 0:
        raise AudioError("The uploaded file is empty.")

    try:
        with sf.SoundFile(audio_path) as handle:
            source_sr = int(handle.samplerate)
            channels = int(handle.channels)
            frames = int(handle.frames)
            if source_sr <= 0 or channels <= 0 or frames <= 0:
                raise AudioError("The uploaded file contains no decodable audio.")
            if frames / source_sr > max_duration_s + 0.01:
                raise AudioError(
                    f"Recording is {frames / source_sr:.1f}s long; the limit is "
                    f"{max_duration_s:.0f}s."
                )
            data = handle.read(dtype="float32", always_2d=True)
    except AudioError:
        raise
    except Exception as exc:  # soundfile raises several backend-specific error types
        raise AudioError(
            "Could not decode this audio file. Try a valid WAV, FLAC, OGG, MP3, or AIFF file."
        ) from exc

    if data.size == 0 or data.shape[0] == 0:
        raise AudioError("The uploaded file contains no decodable audio.")

    source_duration = data.shape[0] / source_sr
    if source_duration > max_duration_s + 0.05:
        raise AudioError(
            f"Recording is {source_duration:.1f}s long; the limit is {max_duration_s:.0f}s."
        )

    mono = data.mean(axis=1).astype(np.float32, copy=False)
    mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)

    if source_sr != target_sr:
        divisor = math.gcd(source_sr, target_sr)
        up = target_sr // divisor
        down = source_sr // divisor
        samples = resample_poly(mono, up, down).astype(np.float32, copy=False)
    else:
        samples = mono

    if samples.size == 0:
        raise AudioError("The uploaded file contains no decodable audio.")

    samples = np.clip(samples, -1.0, 1.0).astype(np.float32, copy=False)
    duration_s = samples.size / target_sr
    return DecodedAudio(
        samples=samples,
        duration_s=float(duration_s),
        original_sample_rate=source_sr,
        original_channels=channels,
        target_sample_rate=target_sr,
        peaks=compute_waveform_peaks(samples),
    )
