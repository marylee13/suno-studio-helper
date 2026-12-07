"""
Мини-студия и мастеринг для Suno Studio Helper.
Упрощённый порт логики из audio-studio.ts (ffmpeg-фильтры + профили).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

StudioEffect = Literal["air", "church", "streaming", "vocal", "dense", "natural"]

PROFILE_META = {
    "streaming": {
        "label": "Мастер для стриминга",
        "filename": "streaming-master.mp3",
        "target_lufs": -14.0,
        "description": "Целевой -14 LUFS, мягкая сатурация, готово для Spotify / Apple Music / VK",
    },
    "vocal": {
        "label": "Вокал впереди",
        "filename": "vocal-forward-master.mp3",
        "target_lufs": -13.0,
        "description": "Акцент на присутствии вокала и воздухе вверху",
    },
    "dense": {
        "label": "Плотный коммерческий мастер",
        "filename": "dense-master.mp3",
        "target_lufs": -10.5,
        "description": "Максимальная плотность и громкость без сильного клиппинга",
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
        "description": "Лёгкий high-shelf и стерео-расширение",
    },
    "church": {
        "label": "Пустая церковь",
        "filename": "empty-church.mp3",
        "target_lufs": None,
        "description": "Короткий реверб / атмосфера без сильных повторов",
    },
}


@dataclass
class StudioResult:
    buffer: bytes
    size_kb: int
    filename: str
    effect_label: str
    report: dict | None = None


def _ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def process_studio_effect(
    input_bytes: bytes,
    input_ext: str,
    effect: StudioEffect,
) -> StudioResult:
    """Применить выбранный эффект / мастер-профиль к аудио."""
    if not _ffmpeg_available():
        raise RuntimeError(
            "ffmpeg не найден. На Streamlit Cloud добавь `ffmpeg` в packages.txt "
            "или запускай локально с установленным ffmpeg."
        )

    meta = PROFILE_META[effect]
    with tempfile.TemporaryDirectory(prefix="suno-studio-") as tmp:
        tmp_path = Path(tmp)
        input_path = tmp_path / f"input.{input_ext.lstrip('.')}"
        output_path = tmp_path / meta["filename"]

        input_path.write_bytes(input_bytes)

        if effect in ("air", "church"):
            filters = _simple_effect_filters(effect)
        else:
            filters = _mastering_filters(effect)

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-af",
            filters,
            "-ar",
            "44100",
            "-ac",
            "2",
            "-b:a",
            "320k",
            str(output_path),
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg error:\n{result.stderr[-1500:]}")

        out_bytes = output_path.read_bytes()
        size_kb = round(len(out_bytes) / 1024)

        return StudioResult(
            buffer=out_bytes,
            size_kb=size_kb,
            filename=meta["filename"],
            effect_label=meta["label"],
            report={
                "profile": effect,
                "description": meta["description"],
                "target_lufs": meta.get("target_lufs"),
            },
        )


def _simple_effect_filters(effect: str) -> str:
    if effect == "air":
        return (
            "highpass=f=70:poles=2,"
            "equalizer=f=3500:width_type=q:width=0.9:g=1.2,"
            "equalizer=f=11500:width_type=o:width=1:g=1.8,"
            "acompressor=threshold=-20dB:ratio=1.35:attack=20:release=160:makeup=1.5:knee=3,"
            "stereotools=mlev=1:slev=1.15,"
            "alimiter=limit=0.891:attack=5:release=80:level=false"
        )
    # church
    return (
        "highpass=f=100:poles=2,"
        "aecho=0.86:0.30:120|240|390|600:0.16|0.10|0.06|0.03,"
        "lowpass=f=16000:poles=2,"
        "alimiter=limit=0.891:attack=5:release=100:level=false"
    )


def _mastering_filters(profile: str) -> str:
    """Упрощённые, но рабочие фильтры под профили."""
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
    else:  # natural
        base += [
            "volume=0.25dB",
            "asoftclip=type=tanh:threshold=0.99:output=0.99:oversample=4",
            "alimiter=limit=0.97:attack=5:release=80:level=false",
        ]

    return ",".join(base)


def trim_audio(
    input_bytes: bytes,
    input_ext: str,
    start_sec: float = 0.0,
    end_sec: float | None = None,
) -> bytes:
    """Обрезать трек (для подготовки к конкурсу или студии)."""
    if not _ffmpeg_available():
        raise RuntimeError("ffmpeg не найден")

    with tempfile.TemporaryDirectory(prefix="suno-trim-") as tmp:
        tmp_path = Path(tmp)
        inp = tmp_path / f"in.{input_ext.lstrip('.')}"
        out = tmp_path / "out.mp3"
        inp.write_bytes(input_bytes)

        cmd = ["ffmpeg", "-y", "-i", str(inp)]
        if start_sec > 0:
            cmd += ["-ss", str(start_sec)]
        if end_sec is not None and end_sec > start_sec:
            cmd += ["-to", str(end_sec)]
        cmd += ["-ar", "44100", "-ac", "2", "-b:a", "320k", str(out)]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        if result.returncode != 0:
            raise RuntimeError(result.stderr[-1000:])
        return out.read_bytes()
