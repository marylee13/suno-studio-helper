"""
Мини-студия, мастеринг и очистка трека для Suno Studio Helper.
Порт логики из audio-studio.ts + audio-cleaner.ts (ffmpeg).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

StudioEffect = Literal["air", "church", "streaming", "vocal", "dense", "natural"]

PROFILE_META = {
    "streaming": {
        "label": "Мастер для стриминга",
        "filename": "streaming-master.mp3",
        "target_lufs": -14.0,
        "description": "Целевой −14 LUFS, мягкая сатурация — Spotify / Apple Music / VK",
    },
    "vocal": {
        "label": "Вокал впереди",
        "filename": "vocal-forward-master.mp3",
        "target_lufs": -13.0,
        "description": "Присутствие вокала и воздух вверху",
    },
    "dense": {
        "label": "Плотный коммерческий мастер",
        "filename": "dense-master.mp3",
        "target_lufs": -10.5,
        "description": "Максимальная плотность без жёсткого клиппинга",
    },
    "natural": {
        "label": "Естественный мастер",
        "filename": "natural-master.mp3",
        "target_lufs": -14.0,
        "description": "Минимальная обработка, сохранение динамики",
    },
    "air": {
        "label": "Воздух и объём",
        "filename": "air-and-space.mp3",
        "target_lufs": None,
        "description": "High-shelf и лёгкое стерео-расширение",
    },
    "church": {
        "label": "Пустая церковь",
        "filename": "empty-church.mp3",
        "target_lufs": None,
        "description": "Короткий реверб / атмосфера без сильных повторов",
    },
}

TARGET_LUFS = -14.0
TARGET_TRUE_PEAK = -1.0
TARGET_LRA = 7.0
LIMITER_CEILING = 0.891


@dataclass
class StudioResult:
    buffer: bytes
    size_kb: int
    filename: str
    effect_label: str
    report: dict | None = None
    format: str = "mp3"


@dataclass
class CleanResult:
    buffer: bytes
    size_kb: int
    filename: str
    format: str
    report: dict = field(default_factory=dict)


def _ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _run_ffmpeg(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["ffmpeg", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def process_studio_effect(
    input_bytes: bytes,
    input_ext: str,
    effect: StudioEffect,
) -> StudioResult:
    if not _ffmpeg_available():
        raise RuntimeError(
            "ffmpeg не найден. На Streamlit Cloud добавь `ffmpeg` в packages.txt."
        )

    meta = PROFILE_META[effect]
    with tempfile.TemporaryDirectory(prefix="suno-studio-") as tmp:
        tmp_path = Path(tmp)
        input_path = tmp_path / f"input.{input_ext.lstrip('.')}"
        output_path = tmp_path / meta["filename"]
        input_path.write_bytes(input_bytes)

        if effect in ("air", "church"):
            filters = _simple_effect_filters(effect)
            target = None
        else:
            filters = _mastering_filters(effect)
            target = meta.get("target_lufs")

        if target is not None:
            filters = f"{filters},loudnorm=I={target}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA}:linear=true"

        cmd = [
            "-y",
            "-i", str(input_path),
            "-af", filters,
            "-ar", "44100",
            "-ac", "2",
            "-b:a", "320k",
            str(output_path),
        ]
        result = _run_ffmpeg(cmd)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg error:\n{(result.stderr or '')[-1500:]}")

        out_bytes = output_path.read_bytes()
        return StudioResult(
            buffer=out_bytes,
            size_kb=round(len(out_bytes) / 1024),
            filename=meta["filename"],
            effect_label=meta["label"],
            report={
                "profile": effect,
                "description": meta["description"],
                "target_lufs": target,
            },
            format="mp3",
        )


def clean_track(
    input_bytes: bytes,
    input_ext: str = "mp3",
    output_format: Literal["wav", "mp3"] = "wav",
) -> CleanResult:
    """Очистка / адаптивный мастер (порт audio-cleaner.ts)."""
    if not _ffmpeg_available():
        raise RuntimeError("ffmpeg не найден")

    with tempfile.TemporaryDirectory(prefix="suno-clean-") as tmp:
        tmp_path = Path(tmp)
        input_path = tmp_path / f"input.{input_ext.lstrip('.')}"
        input_path.write_bytes(input_bytes)

        measure = _measure_loudness(str(input_path))
        adaptive_filters, corrections = _build_adaptive_filters(measure)

        if measure:
            loudnorm = (
                f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA}:"
                f"measured_I={measure['input_i']}:measured_LRA={measure['input_lra']}:"
                f"measured_TP={measure['input_tp']}:measured_thresh={measure['input_thresh']}:"
                f"offset={measure['target_offset']}:linear=true"
            )
        else:
            loudnorm = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA}:linear=true"

        limiter = (
            f"alimiter=level_in=1:level_out=1:limit={LIMITER_CEILING}:"
            "attack=5:release=80:level=false:latency=true"
        )
        chain = ",".join([*adaptive_filters, loudnorm, limiter])

        if output_format == "wav":
            out_name = "cleaned.wav"
            out_path = tmp_path / out_name
            codec_args = ["-codec:a", "pcm_s24le", "-ar", "44100"]
        else:
            out_name = "cleaned.mp3"
            out_path = tmp_path / out_name
            codec_args = ["-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", "-ac", "2"]

        cmd = [
            "-y", "-i", str(input_path),
            "-map", "0:a:0", "-vn",
            "-af", chain,
            *codec_args,
            str(out_path),
        ]
        result = _run_ffmpeg(cmd, timeout=150)
        if result.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 100:
            raise RuntimeError(f"Очистка не удалась:\n{(result.stderr or '')[-1200:]}")

        out_bytes = out_path.read_bytes()
        after = _measure_loudness(str(out_path))

        report = {
            "corrections": corrections,
            "before_lufs": measure.get("input_i") if measure else None,
            "after_lufs": after.get("input_i") if after else None,
            "before_tp": measure.get("input_tp") if measure else None,
            "after_tp": after.get("input_tp") if after else None,
            "target_lufs": TARGET_LUFS,
            "target_true_peak": TARGET_TRUE_PEAK,
        }

        return CleanResult(
            buffer=out_bytes,
            size_kb=round(len(out_bytes) / 1024),
            filename=out_name,
            format=output_format,
            report=report,
        )


def trim_audio(
    input_bytes: bytes,
    input_ext: str,
    start_sec: float = 0.0,
    end_sec: float | None = None,
) -> bytes:
    if not _ffmpeg_available():
        raise RuntimeError("ffmpeg не найден")

    with tempfile.TemporaryDirectory(prefix="suno-trim-") as tmp:
        tmp_path = Path(tmp)
        inp = tmp_path / f"in.{input_ext.lstrip('.')}"
        out = tmp_path / "out.mp3"
        inp.write_bytes(input_bytes)

        cmd = ["-y", "-i", str(inp)]
        if start_sec > 0:
            cmd += ["-ss", str(start_sec)]
        if end_sec is not None and end_sec > start_sec:
            cmd += ["-to", str(end_sec)]
        cmd += ["-ar", "44100", "-ac", "2", "-b:a", "320k", str(out)]

        result = _run_ffmpeg(cmd, timeout=90)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or "")[-1000:])
        return out.read_bytes()


def _parse_loudnorm_json(output: str) -> dict | None:
    matches = list(re.finditer(r'\{\s*"input_i"[\s\S]*?\}', output))
    if not matches:
        return None
    try:
        parsed = json.loads(matches[-1].group(0))
        values = {
            "input_i": float(parsed["input_i"]),
            "input_tp": float(parsed["input_tp"]),
            "input_lra": float(parsed["input_lra"]),
            "input_thresh": float(parsed["input_thresh"]),
            "target_offset": float(parsed.get("target_offset", 0)),
            "output_i": float(parsed.get("output_i", 0)),
            "output_tp": float(parsed.get("output_tp", 0)),
        }
        if all(v == v for v in values.values()):
            return values
    except Exception:
        pass
    return None


def _measure_loudness(input_path: str) -> dict | None:
    af = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA}:print_format=json"
    result = _run_ffmpeg(
        ["-hide_banner", "-i", input_path, "-map", "0:a:0", "-vn", "-af", af, "-f", "null", "-"],
        timeout=90,
    )
    return _parse_loudnorm_json(f"{result.stdout}\n{result.stderr}")


def _build_adaptive_filters(measure: dict | None) -> tuple[list[str], list[str]]:
    filters: list[str] = ["highpass=f=28:poles=2"]
    corrections: list[str] = ["Удалён технический субниз ниже 28 Гц"]

    filters.append("equalizer=f=5500:width_type=q:width=1.2:g=-1.2")
    corrections.append("Лёгкое смягчение резкости 4–7 кГц (−1.2 дБ)")

    filters.append("equalizer=f=12000:width_type=o:width=1:g=-0.8")
    corrections.append("Контроль ВЧ-фона около 12 кГц (−0.8 дБ)")

    lra = (measure or {}).get("input_lra") or 0
    if lra > 10:
        filters.append(
            "acompressor=threshold=-18dB:ratio=1.35:attack=25:release=180:makeup=1:knee=2.5"
        )
        corrections.append("Мягкая компрессия из-за широкого динамического диапазона")

    return filters, corrections


def _simple_effect_filters(effect: str) -> str:
    if effect == "air":
        return (
            "highpass=f=70:poles=2,"
            "equalizer=f=3500:width_type=q:width=0.9:g=1.2,"
            "equalizer=f=11500:width_type=o:width=1:g=1.8,"
            "acompressor=threshold=-20dB:ratio=1.35:attack=20:release=160:makeup=1.5:knee=3,"
            "stereotools=mlev=1:slev=1.15,"
            f"alimiter=limit={LIMITER_CEILING}:attack=5:release=80:level=false"
        )
    return (
        "highpass=f=100:poles=2,"
        "aecho=0.86:0.30:120|240|390|600:0.16|0.10|0.06|0.03,"
        "lowpass=f=16000:poles=2,"
        f"alimiter=limit={LIMITER_CEILING}:attack=5:release=100:level=false"
    )


def _mastering_filters(profile: str) -> str:
    base = ["highpass=f=28:poles=2"]

    if profile == "vocal":
        base += [
            "equalizer=f=3200:width_type=q:width=0.9:g=1.1",
            "equalizer=f=11500:width_type=o:width=1:g=1.4",
            "acompressor=threshold=-20dB:ratio=1.3:attack=25:release=160:makeup=1:knee=3",
            "stereotools=mlev=1:slev=1.06",
            "alimiter=limit=0.92:attack=5:release=50:level=false",
        ]
    elif profile == "dense":
        base += [
            "acompressor=threshold=-18dB:ratio=1.65:attack=18:release=140:makeup=1.5:knee=3",
            "volume=1dB",
            "asoftclip=type=tanh:threshold=0.94:output=0.94:oversample=4",
            "alimiter=limit=0.94:attack=3:release=40:level=false",
        ]
    elif profile == "streaming":
        base += [
            "acompressor=threshold=-20dB:ratio=1.25:attack=30:release=180:makeup=0.7:knee=3",
            "volume=0.4dB",
            "asoftclip=type=tanh:threshold=0.98:output=0.98:oversample=4",
            "alimiter=limit=0.95:attack=5:release=60:level=false",
        ]
    else:
        base += [
            "volume=0.25dB",
            "asoftclip=type=tanh:threshold=0.99:output=0.99:oversample=4",
            "alimiter=limit=0.97:attack=5:release=80:level=false",
        ]

    return ",".join(base)
