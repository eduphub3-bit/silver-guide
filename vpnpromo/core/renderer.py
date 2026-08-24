"""Обработка одного видеофайла: баннер, вотермарк, уникализация, вызов ffmpeg."""

from __future__ import annotations

import logging
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import qr as qr_mod
from . import watermark as wm_mod
from .banner import Banner
from .config import AppConfig
from .ffmpeg_cmd import (
    BannerPlacement, EncodeSettings, RenderJob, build_banner_encode_command,
    build_command, choose_audio_mode, quote_command,
)
from .probe import NO_WINDOW, VideoInfo, ProbeError, probe
from .unique import CopyPlan, build_banner_spec, derive

LOG = logging.getLogger(__name__)

#: Функция обратного вызова прогресса: (доля 0..1).
ProgressCB = Callable[[float], None]


class RenderCancelled(RuntimeError):
    """Обработка прервана пользователем."""


class RenderError(RuntimeError):
    """Ошибка обработки файла."""


@dataclass
class RenderResult:
    """Итог обработки одной копии."""

    src: str
    dst: str
    ok: bool = False
    error: str = ""
    #: True, если обработка была прервана пользователем, а не сломалась
    cancelled: bool = False
    elapsed: float = 0.0
    plan: CopyPlan | None = None
    info: VideoInfo | None = None
    command: str = ""
    banner_shows: int = 0
    watermark_corner: str = ""
    watermark_opacity: float = 0.0


class Renderer:
    """Рендер одного файла в одну копию.

    Экземпляр не потокобезопасен: на каждый воркер создавайте свой.
    """

    def __init__(
        self,
        cfg: AppConfig,
        ffmpeg: str,
        ffprobe: str,
        cancel: threading.Event | None = None,
    ) -> None:
        self.cfg = cfg
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.cancel = cancel or threading.Event()
        self._proc: subprocess.Popen[bytes] | None = None

    # ------------------------------------------------------------------ #

    def stop(self) -> None:
        """Просит рендер прерваться и убивает текущий процесс ffmpeg."""
        self.cancel.set()
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _check_cancel(self) -> None:
        """Бросает :class:`RenderCancelled`, если пользователь нажал «Стоп»."""
        if self.cancel.is_set():
            raise RenderCancelled("Обработка отменена")

    # ------------------------------------------------------------------ #

    def render(
        self,
        src: str,
        dst: str,
        copy_index: int = 0,
        info: VideoInfo | None = None,
        progress: ProgressCB | None = None,
    ) -> RenderResult:
        """Обрабатывает файл ``src`` и пишет результат в ``dst``.

        Args:
            src: путь к исходному видео.
            dst: путь к результату.
            copy_index: номер копии (влияет на seed).
            info: заранее полученные сведения о файле (иначе будет ffprobe).
            progress: колбэк прогресса 0..1.
        """
        started = time.monotonic()
        res = RenderResult(src=src, dst=dst)
        tmp_dir = ""
        try:
            if info is None:
                info = probe(src, self.ffprobe)
            res.info = info
            self._check_cancel()

            plan = derive(self.cfg, info, copy_index, Path(src).name)
            res.plan = plan
            res.banner_shows = len(plan.starts)

            tmp_dir = tempfile.mkdtemp(prefix="vpnpromo_")
            job = self._build_job(src, dst, info, plan, tmp_dir)
            if job.watermark and job.watermark.segments:
                res.watermark_corner = ("кочующий" if job.watermark.roaming
                                        else job.watermark.segments[0].corner)
                res.watermark_opacity = job.watermark.opacity

            cmd = build_command(job, self.ffmpeg)
            res.command = quote_command(cmd)
            LOG.info("ffmpeg: %s", res.command)
            self._run_ffmpeg(cmd, job.out_duration, progress)

            if not Path(dst).is_file() or Path(dst).stat().st_size == 0:
                raise RenderError("ffmpeg завершился, но файл не создан")
            res.ok = True
        except RenderCancelled:
            _remove(dst)
            res.error = "Отменено"
            res.cancelled = True
        except (ProbeError, RenderError) as exc:
            _remove(dst)
            res.error = str(exc)
            LOG.error("Ошибка обработки %s: %s", src, exc)
        except OSError as exc:
            _remove(dst)
            res.error = f"Ошибка файловой системы: {exc}"
            LOG.exception("Ошибка обработки %s", src)
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            res.elapsed = time.monotonic() - started
        return res

    # ------------------------------------------------------------------ #

    def _build_job(
        self, src: str, dst: str, info: VideoInfo, plan: CopyPlan, tmp_dir: str,
    ) -> RenderJob:
        """Готовит временные файлы (баннер, вотермарк) и собирает задание."""
        cfg = self.cfg
        ctx = cfg.brand.placeholders()

        banner_place: BannerPlacement | None = None
        if cfg.ad.enabled and plan.starts:
            spec = build_banner_spec(plan, cfg, info, self._qr_url(src))
            banner = Banner(spec)
            clip = os.path.join(tmp_dir, "banner.mov")
            self._encode_banner(banner, clip)
            banner_place = BannerPlacement(
                clip_path=clip, x=banner.band_x, y=banner.band_y,
                duration=spec.duration, starts=list(plan.starts),
            )

        wm_plan = None
        wm_path = ""
        if cfg.watermark.enabled:
            rng = random.Random(plan.seed ^ 0x9E3779B97F4A7C15)
            duration = max(0.1, info.duration - plan.trim_start - plan.trim_end)
            wm_plan = wm_mod.build_plan(cfg.watermark, info.width, info.height,
                                        duration, ctx, rng)
            if wm_plan is not None:
                wm_path = os.path.join(tmp_dir, "watermark.png")
                wm_plan.image.save(wm_path)

        container = Path(dst).suffix.lstrip(".").lower() or "mp4"
        encode = EncodeSettings(
            crf=plan.crf,
            preset=cfg.output.preset,
            encoder=self._encoder(),
            audio_bitrate=cfg.output.audio_bitrate,
        )
        return RenderJob(
            src=src, dst=dst, info=info, encode=encode, tweaks=plan.tweaks,
            banner=banner_place, watermark=wm_plan, wm_path=wm_path,
            trim_start=plan.trim_start, trim_end=plan.trim_end,
            metadata=dict(plan.metadata),
            handler_video=plan.handler_video, handler_audio=plan.handler_audio,
            audio_mode=choose_audio_mode(info, container),
            strip_encoder_tag=cfg.unique.meta.enabled and cfg.unique.meta.strip_encoder,
        )

    def _encoder(self) -> str:
        """Выбранный видеокодировщик (с учётом аппаратного ускорения)."""
        out = self.cfg.output
        if not out.hwaccel:
            return "libx264"
        from .probe import pick_hw_encoder
        enc = pick_hw_encoder(self.ffmpeg, out.hwaccel_encoder)
        if enc is None:
            LOG.warning("Аппаратный кодировщик недоступен, используется libx264")
            return "libx264"
        return enc

    def _qr_url(self, src: str) -> str:
        """Ссылка для QR-кода конкретного файла (с UTM-меткой, если включена)."""
        ad = self.cfg.ad
        if not ad.show_qr:
            return ""
        return qr_mod.build_url(self.cfg.brand.link, Path(src).stem, ad.qr_utm)

    # ------------------------------------------------------------------ #

    def _encode_banner(self, banner: Banner, dst: str) -> None:
        """Рендерит кадры баннера и кодирует их в ``.mov`` с альфой."""
        cmd = build_banner_encode_command(
            self.ffmpeg, banner.band_w, banner.band_h, banner.spec.fps, dst)
        LOG.debug("Кодирование баннера: %s", quote_command(cmd))
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        self._proc = proc
        assert proc.stdin is not None
        try:
            for i in range(banner.frame_count()):
                self._check_cancel()
                frame = banner.frame(i / banner.spec.fps)
                proc.stdin.write(frame.tobytes())
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
            err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            code = proc.wait()
            self._proc = None
        self._check_cancel()
        if code != 0 or not Path(dst).is_file():
            raise RenderError(f"Не удалось собрать клип баннера: {err.strip()[:300]}")

    # ------------------------------------------------------------------ #

    def _run_ffmpeg(self, cmd: list[str], duration: float, progress: ProgressCB | None) -> None:
        """Запускает ffmpeg и разбирает поток прогресса."""
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=NO_WINDOW)
        self._proc = proc
        errbuf: list[bytes] = []
        reader = threading.Thread(target=_drain, args=(proc.stderr, errbuf), daemon=True)
        reader.start()
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                if self.cancel.is_set():
                    proc.terminate()
                    raise RenderCancelled("Обработка отменена")
                line = raw.decode("utf-8", "replace").strip()
                if progress is None or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                if key in ("out_time_us", "out_time_ms"):
                    try:
                        us = float(value) * (1.0 if key == "out_time_us" else 1000.0)
                    except ValueError:
                        continue
                    if duration > 0:
                        progress(max(0.0, min(1.0, us / 1e6 / duration)))
                elif key == "progress" and value == "end" and progress:
                    progress(1.0)
        finally:
            code = proc.wait()
            reader.join(timeout=2.0)
            self._proc = None
        if self.cancel.is_set():
            raise RenderCancelled("Обработка отменена")
        if code != 0:
            err = b"".join(errbuf).decode("utf-8", "replace").strip()
            raise RenderError(err[-600:] or f"ffmpeg завершился с кодом {code}")


def _drain(stream, sink: list[bytes]) -> None:
    """Читает поток в список (чтобы ffmpeg не блокировался на stderr)."""
    if stream is None:
        return
    try:
        for chunk in iter(lambda: stream.read(4096), b""):
            sink.append(chunk)
            if len(sink) > 256:
                del sink[:128]
    except (OSError, ValueError):
        pass


def _remove(path: str) -> None:
    """Удаляет недописанный файл, игнорируя ошибки."""
    try:
        p = Path(path)
        if p.is_file():
            p.unlink()
    except OSError:
        pass
