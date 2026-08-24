"""Сборка ``filter_complex`` и полных командных строк ffmpeg.

Модуль ничего не запускает — он только строит списки аргументов. Это позволяет
показывать команду в логе, тестировать её и подменять кодировщик, не трогая
логику рендера.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Sequence

from .probe import VideoInfo
from .watermark import WatermarkPlan

LOG = logging.getLogger(__name__)


def even(value: float) -> int:
    """Ближайшее чётное целое не меньше 2 (требование h264/yuv420p)."""
    return max(2, int(round(value)) // 2 * 2)


# --------------------------------------------------------------------------- #
#  Визуальные микро-правки
# --------------------------------------------------------------------------- #


@dataclass
class VisualTweaks:
    """Параметры визуальной уникализации одного файла."""

    zoom: float = 1.0
    shift_x: float = 0.0          # доля ширины кадра
    shift_y: float = 0.0          # доля высоты кадра
    rotate: float = 0.0           # градусы
    brightness: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    gamma: float = 1.0
    hue: float = 0.0              # градусы
    noise: int = 0
    sharpen: float = 0.0
    hflip: bool = False

    def summary(self) -> str:
        """Короткое описание применённых правок — для CSV-отчёта."""
        parts = []
        if self.hflip:
            parts.append("hflip")
        if abs(self.zoom - 1.0) > 1e-4:
            parts.append(f"zoom={self.zoom:.4f}")
        if abs(self.shift_x) > 1e-5 or abs(self.shift_y) > 1e-5:
            parts.append(f"shift={self.shift_x:+.4f}/{self.shift_y:+.4f}")
        if abs(self.rotate) > 1e-4:
            parts.append(f"rot={self.rotate:+.3f}°")
        if abs(self.brightness) > 1e-4:
            parts.append(f"br={self.brightness:+.4f}")
        if abs(self.contrast - 1.0) > 1e-4:
            parts.append(f"ct={self.contrast:.4f}")
        if abs(self.saturation - 1.0) > 1e-4:
            parts.append(f"sat={self.saturation:.4f}")
        if abs(self.gamma - 1.0) > 1e-4:
            parts.append(f"gm={self.gamma:.4f}")
        if abs(self.hue) > 1e-4:
            parts.append(f"hue={self.hue:+.3f}")
        if self.noise:
            parts.append(f"noise={self.noise}")
        if self.sharpen > 1e-4:
            parts.append(f"sharp={self.sharpen:.3f}")
        return " ".join(parts) or "нет"


def rotation_scale(w: int, h: int, deg: float) -> float:
    """Во сколько раз нужно увеличить кадр, чтобы поворот не оголил углы."""
    if abs(deg) < 1e-6:
        return 1.0
    a = math.radians(abs(deg))
    c, s = math.cos(a), math.sin(a)
    return max((w * c + h * s) / w, (w * s + h * c) / h)


def visual_filters(tw: VisualTweaks, src_w: int, src_h: int) -> tuple[list[str], int, int]:
    """Строит цепочку фильтров визуальной уникализации.

    Returns:
        Кортеж (список фильтров, итоговая ширина, итоговая высота).
        Итоговые размеры всегда чётные.
    """
    out_w, out_h = even(src_w), even(src_h)
    chain: list[str] = []

    if tw.hflip:
        chain.append("hflip")

    zoom = max(1.0, float(tw.zoom))
    rot_scale = rotation_scale(out_w, out_h, tw.rotate)
    total = zoom * rot_scale
    need_geometry = total > 1.0005 or abs(tw.rotate) > 1e-6 \
        or abs(tw.shift_x) > 1e-6 or abs(tw.shift_y) > 1e-6 \
        or out_w != src_w or out_h != src_h

    if need_geometry:
        sw, sh = even(out_w * total), even(out_h * total)
        if (sw, sh) != (src_w, src_h):
            chain.append(f"scale={sw}:{sh}:flags=bicubic")
        if abs(tw.rotate) > 1e-6:
            rad = math.radians(tw.rotate)
            chain.append(f"rotate={rad:.6f}:ow=iw:oh=ih:fillcolor=black")
        max_x, max_y = max(0, sw - out_w), max(0, sh - out_h)
        cx = (sw - out_w) / 2 + tw.shift_x * out_w
        cy = (sh - out_h) / 2 + tw.shift_y * out_h
        cx = int(min(max_x, max(0, round(cx))))
        cy = int(min(max_y, max(0, round(cy))))
        chain.append(f"crop={out_w}:{out_h}:{cx}:{cy}")

    eq: list[str] = []
    if abs(tw.brightness) > 1e-4:
        eq.append(f"brightness={tw.brightness:.4f}")
    if abs(tw.contrast - 1.0) > 1e-4:
        eq.append(f"contrast={tw.contrast:.4f}")
    if abs(tw.saturation - 1.0) > 1e-4:
        eq.append(f"saturation={tw.saturation:.4f}")
    if abs(tw.gamma - 1.0) > 1e-4:
        eq.append(f"gamma={tw.gamma:.4f}")
    if eq:
        chain.append("eq=" + ":".join(eq))
    if abs(tw.hue) > 1e-4:
        chain.append(f"hue=h={tw.hue:.4f}")
    if tw.noise > 0:
        chain.append(f"noise=alls={int(tw.noise)}:allf=t")
    if tw.sharpen > 1e-4:
        chain.append(f"unsharp=5:5:{tw.sharpen:.3f}:5:5:0.0")

    return chain, out_w, out_h


# --------------------------------------------------------------------------- #
#  Задание на рендер
# --------------------------------------------------------------------------- #


@dataclass
class BannerPlacement:
    """Клип баннера и расписание его показов."""

    clip_path: str
    x: int
    y: int
    duration: float
    starts: list[float] = field(default_factory=list)


@dataclass
class EncodeSettings:
    """Параметры кодирования выходного файла."""

    crf: int = 21
    preset: str = "veryfast"
    encoder: str = "libx264"
    pix_fmt: str = "yuv420p"
    profile: str = "high"
    audio_bitrate: str = "160k"
    faststart: bool = True


@dataclass
class RenderJob:
    """Всё, что нужно для одного вызова ffmpeg."""

    src: str
    dst: str
    info: VideoInfo
    encode: EncodeSettings = field(default_factory=EncodeSettings)
    tweaks: VisualTweaks = field(default_factory=VisualTweaks)
    banner: BannerPlacement | None = None
    watermark: WatermarkPlan | None = None
    wm_path: str = ""
    trim_start: float = 0.0
    trim_end: float = 0.0
    metadata: dict[str, str] = field(default_factory=dict)
    handler_video: str = ""
    handler_audio: str = ""
    #: порядок дорожек в контейнере уже задан; здесь — только теги
    audio_mode: str = "copy"      # copy | encode | none
    #: убрать тег encoder=LavfXX (иначе muxer перезаписывает свой)
    strip_encoder_tag: bool = True

    @property
    def out_duration(self) -> float:
        """Длительность результата после обрезки краёв."""
        return max(0.1, self.info.duration - self.trim_start - self.trim_end)


#: Кодеки, которые можно скопировать в mp4 без перекодирования.
MP4_AUDIO_COPY_OK = {"aac", "mp3", "alac", "ac3", "eac3"}
MKV_AUDIO_COPY_OK = MP4_AUDIO_COPY_OK | {"opus", "vorbis", "flac", "pcm_s16le"}


def choose_audio_mode(info: VideoInfo, container: str) -> str:
    """Решает, копировать звук, перекодировать или его нет вовсе."""
    if not info.has_audio:
        return "none"
    ok = MKV_AUDIO_COPY_OK if container in ("mkv", "webm") else MP4_AUDIO_COPY_OK
    return "copy" if info.acodec in ok else "encode"


def encoder_quality_args(enc: EncodeSettings) -> list[str]:
    """Аргументы качества под конкретный кодировщик (CRF или его аналог)."""
    crf = max(0, min(51, int(enc.crf)))
    name = enc.encoder
    if name == "libx264":
        return ["-preset", enc.preset, "-crf", str(crf)]
    if name == "h264_nvenc":
        preset = {"ultrafast": "p1", "superfast": "p1", "veryfast": "p2",
                  "faster": "p3", "fast": "p4", "medium": "p5", "slow": "p6"}.get(enc.preset, "p4")
        return ["-preset", preset, "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
    if name == "h264_qsv":
        return ["-global_quality", str(crf), "-look_ahead", "0"]
    if name == "h264_videotoolbox":
        # у VideoToolbox нет CRF: пересчитываем в шкалу качества 1..100
        q = int(max(20, min(95, round(100 - (crf - 16) * 3.0))))
        return ["-q:v", str(q)]
    if name == "h264_amf":
        return ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
    return ["-crf", str(crf)]


# --------------------------------------------------------------------------- #
#  Граф фильтров
# --------------------------------------------------------------------------- #


def build_filter_complex(job: RenderJob) -> tuple[str, str, int]:
    """Собирает ``filter_complex``.

    Returns:
        Кортеж (текст графа, метка выходного видео, число доп. входов).
    """
    parts: list[str] = []
    chain, out_w, out_h = visual_filters(job.tweaks, job.info.width, job.info.height)
    base = "[0:v]" + (",".join(chain) if chain else "null") + "[base]"
    parts.append(base)

    cur = "base"
    extra_inputs = 0

    if job.banner is not None and job.banner.starts:
        extra_inputs += 1
        idx = extra_inputs
        b = job.banner
        n = len(b.starts)
        labels = [f"b{i}" for i in range(n)]
        parts.append(f"[{idx}:v]format=rgba,split={n}" + "".join(f"[{l}]" for l in labels)
                     if n > 1 else f"[{idx}:v]format=rgba[{labels[0]}]")
        for i, (lbl, start) in enumerate(zip(labels, b.starts)):
            delayed = f"s{i}"
            if start > 0.001:
                parts.append(
                    f"[{lbl}]tpad=start_duration={start:.3f}:start_mode=add:"
                    f"color=0x00000000,setpts=PTS-STARTPTS[{delayed}]")
            else:
                parts.append(f"[{lbl}]setpts=PTS-STARTPTS[{delayed}]")
            nxt = f"v{i}"
            end = start + b.duration
            parts.append(
                f"[{cur}][{delayed}]overlay={b.x}:{b.y}:"
                f"enable='between(t,{start:.3f},{end:.3f})':"
                f"repeatlast=0:eof_action=pass[{nxt}]")
            cur = nxt

    plan = job.watermark
    if plan is not None and job.wm_path:
        extra_inputs += 1
        idx = extra_inputs
        segs = plan.segments
        animated = plan.fade_in > 0.01 or plan.roaming
        if not animated:
            parts.append(f"[{idx}:v]format=rgba[wm0]")
            parts.append(f"[{cur}][wm0]overlay={segs[0].x}:{segs[0].y}[wout]")
            cur = "wout"
        else:
            n = len(segs)
            labels = [f"w{i}" for i in range(n)]
            parts.append(f"[{idx}:v]format=rgba,split={n}" + "".join(f"[{l}]" for l in labels)
                         if n > 1 else f"[{idx}:v]format=rgba[{labels[0]}]")
            for i, (lbl, seg) in enumerate(zip(labels, segs)):
                fades: list[str] = []
                if i == 0 and plan.fade_in > 0.01:
                    fades.append(f"fade=t=in:st=0:d={plan.fade_in:.3f}:alpha=1")
                elif i > 0:
                    fades.append(f"fade=t=in:st={seg.start:.3f}:d={plan.fade:.3f}:alpha=1")
                if plan.roaming and i < n - 1:
                    out_st = max(0.0, seg.end - plan.fade)
                    fades.append(f"fade=t=out:st={out_st:.3f}:d={plan.fade:.3f}:alpha=1")
                fl = ("," + ",".join(fades)) if fades else ""
                parts.append(f"[{lbl}]format=rgba{fl}[wf{i}]")
                nxt = f"wv{i}"
                enable = (f":enable='between(t,{seg.start:.3f},{seg.end:.3f})'"
                          if plan.roaming else "")
                parts.append(f"[{cur}][wf{i}]overlay={seg.x}:{seg.y}{enable}[{nxt}]")
                cur = nxt

    parts.append(f"[{cur}]format={job.encode.pix_fmt}[vout]")
    return ";".join(parts), "vout", extra_inputs


def build_command(job: RenderJob, ffmpeg: str) -> list[str]:
    """Полная командная строка ffmpeg для обработки одного файла."""
    graph, out_label, _ = build_filter_complex(job)

    cmd: list[str] = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                      "-progress", "pipe:1", "-nostats"]

    if job.trim_start > 0.001:
        cmd += ["-ss", f"{job.trim_start:.3f}"]
    cmd += ["-i", job.src]
    if job.trim_end > 0.001 or job.trim_start > 0.001:
        cmd += ["-t", f"{job.out_duration:.3f}"]

    if job.banner is not None and job.banner.starts:
        cmd += ["-i", job.banner.clip_path]

    plan = job.watermark
    if plan is not None and job.wm_path:
        if plan.fade_in > 0.01 or plan.roaming:
            fps = max(1, int(round(job.info.fps)))
            cmd += ["-loop", "1", "-framerate", str(fps),
                    "-t", f"{job.out_duration:.3f}", "-i", job.wm_path]
        else:
            cmd += ["-i", job.wm_path]

    cmd += ["-filter_complex", graph, "-map", f"[{out_label}]"]

    if job.audio_mode == "none":
        cmd += ["-an"]
    else:
        cmd += ["-map", "0:a:0?"]
        if job.audio_mode == "copy":
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", job.encode.audio_bitrate]

    cmd += ["-c:v", job.encode.encoder]
    cmd += encoder_quality_args(job.encode)
    cmd += ["-pix_fmt", job.encode.pix_fmt]
    if job.encode.profile:
        cmd += ["-profile:v", job.encode.profile]
    is_mp4 = job.dst.lower().endswith((".mp4", ".mov", ".m4v"))
    if is_mp4:
        # use_metadata_tags обязателен: без него mp4-muxer выбрасывает
        # нестандартные ключи вроде com.android.* и com.apple.quicktime.*
        flags = ["+use_metadata_tags"]
        if job.encode.faststart:
            flags.insert(0, "+faststart")
        cmd += ["-movflags", "".join(flags)]
    if job.strip_encoder_tag:
        cmd += ["-fflags", "+bitexact"]

    cmd += ["-map_metadata", "-1", "-map_chapters", "-1"]
    for key, value in job.metadata.items():
        cmd += ["-metadata", f"{key}={value}"]
    if job.handler_video:
        cmd += ["-metadata:s:v:0", f"handler_name={job.handler_video}"]
    if job.handler_audio and job.audio_mode != "none":
        cmd += ["-metadata:s:a:0", f"handler_name={job.handler_audio}"]

    cmd += [job.dst]
    return cmd


def build_banner_encode_command(
    ffmpeg: str, width: int, height: int, fps: int, dst: str,
) -> list[str]:
    """Команда кодирования кадров баннера в ``.mov`` с альфой (qtrle/argb)."""
    return [
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba",
        "-s", f"{width}x{height}", "-r", str(fps),
        "-i", "pipe:0",
        "-c:v", "qtrle", "-pix_fmt", "argb",
        dst,
    ]


def quote_command(cmd: Sequence[str]) -> str:
    """Читаемое представление команды для лога."""
    out = []
    for a in cmd:
        out.append(f'"{a}"' if (" " in a or ";" in a or "'" in a) else a)
    return " ".join(out)
