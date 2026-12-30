"""Конвертация медиа (фото/видео) -> стикер (WebP) / gif.

Требует: Pillow (уже есть) + imageio/imageio-ffmpeg (для видео).
При отсутствии imageio/video-библиотек видео-операции возвращают None.
"""
from __future__ import annotations

import io
import os
import tempfile
from typing import Optional

from PIL import Image, ImageOps

try:
    import imageio
    import imageio_ffmpeg

    _HAS_VIDEO = True
except Exception:  # pragma: no cover - depends on environment
    imageio = None  # type: ignore[assignment]
    _HAS_VIDEO = False

MAX_STICKER_DIM = 512
MAX_GIF_FRAMES = 40
MAX_GIF_DIM = 480


def _fit(im: Image.Image, max_dim: int) -> Image.Image:
    w, h = im.size
    if max(w, h) <= max_dim:
        return im
    scale = max_dim / max(w, h)
    return im.resize((int(w * scale), int(h * scale)), Image.LANCZOS)


async def download_media(bot, file_id: str) -> bytes:
    file_info = await bot.get_file(file_id)
    buf = await bot.download_file(file_info.file_path)
    return buf.read()


def _media_file_id(msg) -> Optional[tuple[str, str]]:
    """Возвращает (file_id, media_type) для фото или видео, иначе None."""
    if getattr(msg, "photo", None):
        return msg.photo[-1].file_id, "photo"
    if getattr(msg, "video", None):
        return msg.video.file_id, "video"
    return None


def photo_to_sticker(data: bytes) -> tuple[bytes, str]:
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im = ImageOps.exif_transpose(im)
    im = _fit(im, MAX_STICKER_DIM)
    out = io.BytesIO()
    im.save(out, format="WEBP", quality=90, method=6)
    out.name = "sticker.webp"
    out.seek(0)
    return out.read(), "sticker.webp"


def photo_to_gif(data: bytes) -> tuple[bytes, str]:
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im = ImageOps.exif_transpose(im)
    im = _fit(im, MAX_GIF_DIM)
    out = io.BytesIO()
    im.save(out, format="GIF")
    out.name = "sticker.gif"
    out.seek(0)
    return out.read(), "sticker.gif"


def video_to_sticker(data: bytes) -> Optional[tuple[bytes, str]]:
    if not _HAS_VIDEO:
        return None
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        tmp.write(data)
        path = tmp.name
    try:
        reader = imageio.get_reader(path, "ffmpeg")
        try:
            frame = reader.get_next_data()
        finally:
            reader.close()
    except Exception:
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if frame is None:
        return None
    im = Image.fromarray(frame).convert("RGB")
    im = ImageOps.exif_transpose(im)
    im = _fit(im, MAX_STICKER_DIM)
    out = io.BytesIO()
    im.save(out, format="WEBP", quality=90, method=6)
    out.name = "sticker.webp"
    out.seek(0)
    return out.read(), "sticker.webp"


def video_to_gif(data: bytes) -> Optional[tuple[bytes, str]]:
    if not _HAS_VIDEO:
        return None
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        tmp.write(data)
        path = tmp.name
    try:
        reader = imageio.get_reader(path, "ffmpeg")
        try:
            frames = []
            for im in reader:
                pil = Image.fromarray(im).convert("RGB")
                pil = _fit(pil, MAX_GIF_DIM)
                frames.append(pil)
                if len(frames) >= MAX_GIF_FRAMES:
                    break
        finally:
            reader.close()
    except Exception:
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if not frames:
        return None
    out = io.BytesIO()
    frames[0].save(
        out,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    out.name = "video.gif"
    out.seek(0)
    return out.read(), "video.gif"
