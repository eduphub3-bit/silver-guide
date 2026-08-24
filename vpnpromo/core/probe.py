"""Поиск ffmpeg/ffprobe и получение параметров видеофайла."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from .config import PKG_ROOT, app_dir

LOG = logging.getLogger(__name__)

#: Флаг для subprocess, скрывающий консольное окно на Windows.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]


class ProbeError(RuntimeError):
    """Не удалось получить сведения о файле."""


def _exe(name: str) -> str:
    """Добавляет .exe к имени на Windows."""
    return f"{name}.exe" if os.name == "nt" else name


def find_binary(name: str, configured: str = "") -> str:
    """Ищет бинарник ffmpeg/ffprobe: настройки → ./bin/ → PATH.

    Args:
        name: ``ffmpeg`` или ``ffprobe``.
        configured: путь из настроек (может быть пустым или каталогом).

    Returns:
        Путь к исполняемому файлу.

    Raises:
        ProbeError: если бинарник не найден.
    """
    cand: list[Path] = []
    if configured:
        p = Path(configured).expanduser()
        if p.is_dir():
            cand.append(p / _exe(name))
        else:
            # в настройках мог быть указан путь к ffmpeg, а нужен ffprobe рядом
            cand.append(p)
            cand.append(p.parent / _exe(name))
    base = app_dir()
    cand.append(base / "bin" / _exe(name))
    cand.append(base.parent / "bin" / _exe(name))
    if base != PKG_ROOT:
        cand.append(PKG_ROOT / "bin" / _exe(name))

    for c in cand:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)

    found = shutil.which(name)
    if found:
        return found
    raise ProbeError(
        f"Не найден {name}. Укажите путь на вкладке «Вывод», положите его в ./bin/ "
        f"или добавьте в PATH."
    )


def ffmpeg_version(ffmpeg: str) -> str:
    """Возвращает первую строку вывода ``ffmpeg -version``."""
    try:
        out = subprocess.run(
            [ffmpeg, "-version"],
            capture_output=True, text=True, timeout=15,
            creationflags=NO_WINDOW, encoding="utf-8", errors="replace",
        )
        return (out.stdout or out.stderr).splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError, IndexError) as exc:
        raise ProbeError(f"ffmpeg не запускается: {exc}") from exc


def available_encoders(ffmpeg: str) -> set[str]:
    """Список доступных видеокодировщиков (для автоопределения HW-ускорения)."""
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=25,
            creationflags=NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        LOG.warning("Не удалось получить список энкодеров: %s", exc)
        return set()
    names: set[str] = set()
    for line in (out.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    return names


#: Приоритет аппаратных H.264-энкодеров.
HW_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_videotoolbox", "h264_amf", "h264_vaapi")


def pick_hw_encoder(ffmpeg: str, preferred: str = "auto") -> str | None:
    """Выбирает доступный аппаратный энкодер или ``None``."""
    enc = available_encoders(ffmpeg)
    if preferred and preferred != "auto":
        return preferred if preferred in enc else None
    for name in HW_ENCODERS:
        if name in enc:
            return name
    return None


@dataclass
class VideoInfo:
    """Параметры входного видеофайла."""

    path: str
    duration: float
    #: размеры, как их видит фильтр-граф ffmpeg (с учётом авто-поворота)
    width: int
    height: int
    fps: float
    rotate: int
    has_audio: bool
    vcodec: str = ""
    acodec: str = ""
    #: размеры, записанные в потоке (до применения матрицы поворота)
    raw_width: int = 0
    raw_height: int = 0
    nb_frames: int = 0
    size_bytes: int = 0
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def aspect(self) -> float:
        """Соотношение сторон width/height."""
        return self.width / self.height if self.height else 1.0

    @property
    def is_vertical(self) -> bool:
        """True для вертикальных роликов (9:16 и т. п.)."""
        return self.aspect < 0.95

    def describe(self) -> str:
        """Короткое человекочитаемое описание для таблицы очереди."""
        return f"{self.width}×{self.height} · {self.fps:.0f} fps"


def _parse_fps(value: str | None) -> float:
    """Преобразует строку вида ``30000/1001`` в float."""
    if not value:
        return 0.0
    try:
        f = Fraction(value)
        return float(f) if f.denominator else 0.0
    except (ZeroDivisionError, ValueError):
        return 0.0


def _rotation(stream: dict) -> int:
    """Извлекает угол поворота из тегов или display matrix."""
    tags = stream.get("tags") or {}
    for key in ("rotate", "rotation"):
        if key in tags:
            try:
                return int(float(tags[key])) % 360
            except (TypeError, ValueError):
                pass
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                return int(round(-float(sd["rotation"]))) % 360
            except (TypeError, ValueError):
                pass
    return 0


def probe(path: str | os.PathLike[str], ffprobe: str) -> VideoInfo:
    """Возвращает :class:`VideoInfo` для файла через ffprobe.

    Raises:
        ProbeError: файл не читается или не содержит видеодорожки.
    """
    p = str(path)
    cmd = [
        ffprobe, "-v", "error", "-hide_banner",
        "-print_format", "json",
        "-show_format", "-show_streams",
        p,
    ]
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=120,
            creationflags=NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProbeError(f"ffprobe не запустился: {exc}") from exc
    if res.returncode != 0:
        raise ProbeError(f"ffprobe вернул ошибку: {(res.stderr or '').strip()[:400]}")
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError(f"Не удалось разобрать ответ ffprobe: {exc}") from exc

    streams = data.get("streams") or []
    vstreams = [s for s in streams if s.get("codec_type") == "video"
                and s.get("disposition", {}).get("attached_pic", 0) != 1]
    if not vstreams:
        raise ProbeError("В файле нет видеодорожки")
    v = vstreams[0]
    astreams = [s for s in streams if s.get("codec_type") == "audio"]

    fmt = data.get("format") or {}
    duration = 0.0
    for src in (v.get("duration"), fmt.get("duration")):
        try:
            duration = float(src)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue

    fps = _parse_fps(v.get("avg_frame_rate")) or _parse_fps(v.get("r_frame_rate")) or 25.0
    if not (0.1 < fps < 1000):
        fps = 25.0

    raw_w, raw_h = int(v.get("width") or 0), int(v.get("height") or 0)
    if raw_w <= 0 or raw_h <= 0:
        raise ProbeError("Не удалось определить разрешение видео")

    rot = _rotation(v)
    # ffmpeg по умолчанию авто-поворачивает кадр при декодировании,
    # поэтому фильтр-граф увидит уже перевёрнутые размеры.
    if rot in (90, 270):
        width, height = raw_h, raw_w
    else:
        width, height = raw_w, raw_h

    try:
        nb = int(v.get("nb_frames") or 0)
    except (TypeError, ValueError):
        nb = 0
    if nb <= 0 and duration:
        nb = int(duration * fps)

    try:
        size = int(fmt.get("size") or 0)
    except (TypeError, ValueError):
        size = 0

    return VideoInfo(
        path=p,
        duration=max(0.0, duration),
        width=width, height=height,
        fps=fps, rotate=rot,
        has_audio=bool(astreams),
        vcodec=str(v.get("codec_name") or ""),
        acodec=str(astreams[0].get("codec_name")) if astreams else "",
        raw_width=raw_w, raw_height=raw_h,
        nb_frames=nb, size_bytes=size,
        tags={str(k): str(x) for k, x in (fmt.get("tags") or {}).items()},
    )
