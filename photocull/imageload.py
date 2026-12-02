"""统一图片加载：普通图片走 Pillow+ICC，RAW 走 rawpy，输出 sRGB QImage。"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from PySide6.QtGui import QImage

from . import color, formats, rawdecode
from .imgutil import np_to_qimage

_wb = "camera"  # camera | auto | daylight


def set_wb(mode: str):
    global _wb
    _wb = mode if mode in ("camera", "auto", "daylight") else "camera"


def get_wb() -> str:
    return _wb


def load_image(path: str | Path):
    """解码为 sRGB QImage。返回 (QImage|None, info_dict)。"""
    path = str(path)
    cat = formats.category(path)
    info = {"path": path, "format": "", "width": 0, "height": 0,
            "color": "sRGB", "category": cat}

    if cat == "raw":
        # TODO(待做): DJI Flat DNG 完整解码色彩待校准（libraw 读不到色彩矩阵）
        # 暂时用内嵌 JPEG 预览显示（相机已渲染，色彩正确）
        if Path(path).suffix.lower() == ".dng":
            arr = rawdecode.load_raw_thumb_array(path)
            if arr is not None:
                info["width"], info["height"] = arr.shape[1], arr.shape[0]
                info["format"] = "DNG (内嵌预览)"
                info["color"] = "sRGB · JPEG预览"
                return np_to_qimage(np.ascontiguousarray(arr)), info
        arr = rawdecode.load_raw_array(path, wb=_wb)
        info["width"], info["height"] = arr.shape[1], arr.shape[0]
        info["format"] = "RAW (libraw)"
        info["color"] = "sRGB · 相机白平衡"
        return np_to_qimage(arr), info

    if cat == "image":
        try:
            with Image.open(path) as img:
                img.load()
                img = ImageOps.exif_transpose(img)  # 应用 EXIF 方向
                arr = color.to_srgb_array(img)
                info["width"], info["height"] = arr.shape[1], arr.shape[0]
                info["format"] = (img.format or Path(path).suffix[1:].upper())
                has_icc = bool(img.info.get("icc_profile"))
                info["color"] = "sRGB · ICC转换" if has_icc else "sRGB"
                return np_to_qimage(arr), info
        except Exception as e:
            info["error"] = str(e)
            return None, info

    return None, info


def downscale_array(arr: np.ndarray, max_width: int) -> np.ndarray:
    h, w = arr.shape[:2]
    if max_width and w > max_width:
        nh = max(2, round(h * max_width / w))
        img = Image.fromarray(arr)
        img = img.resize((max_width, nh), Image.LANCZOS)
        return np.asarray(img)
    return arr


def load_thumbnail(path: str | Path, size: int = 256) -> QImage | None:
    """生成小缩略图（供底栏电影胶片使用），快速路径。"""
    path = str(path)
    cat = formats.category(path)
    try:
        if cat == "raw":
            arr = rawdecode.load_raw_thumb_array(path)
            if arr is None:
                arr = rawdecode.load_raw_array(path, wb=_wb)
        elif cat == "image":
            with Image.open(path) as img:
                img.draft("RGB", (size * 2, size * 2))
                img.load()
                img = ImageOps.exif_transpose(img)
                arr = color.to_srgb_array(img)
        else:
            return None
        img = Image.fromarray(arr)
        img.thumbnail((size, size), Image.LANCZOS)
        return np_to_qimage(np.asarray(img))
    except Exception:
        return None


def load_raw_preview(path: str | Path) -> QImage | None:
    """RAW 内嵌 JPEG 预览（快速），无则返回 None。"""
    arr = rawdecode.load_raw_thumb_array(str(path))
    if arr is None:
        return None
    return np_to_qimage(np.ascontiguousarray(arr))


def read_date(path: str | Path) -> float | None:
    """读取拍摄时间（EXIF DateTimeOriginal → epoch 秒）。失败返回 None。"""
    import datetime
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            dt = None
            for tag in (0x9003, 0x0132):
                v = exif.get(tag)
                if v:
                    dt = str(v).strip()
                    break
            if dt:
                dt = dt.replace("\x00", "").strip()
                for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                            "%Y:%m:%d %H:%M"):
                    try:
                        return datetime.datetime.strptime(dt, fmt).timestamp()
                    except ValueError:
                        continue
    except Exception:
        pass
    return None


def read_exif(path: str | Path) -> dict:
    """读取图片 EXIF，返回 中文标签 -> 字符串 字典（按拍摄信息排序）。"""
    path = str(path)
    out: dict[str, str] = {}
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if not exif:
                return out

            def num(v):
                try:
                    return float(v)
                except Exception:
                    return None

            def g(tag):
                v = exif.get(tag)
                return v if v is not None else None

            make, model = g(0x010F), g(0x0110)
            if make or model:
                out["相机"] = f"{make or ''} {model or ''}".strip()
            dt = g(0x9003) or g(0x0132)
            if dt:
                out["拍摄时间"] = str(dt)

            sub = exif.get_ifd(0x8769)
            if sub:
                def sg(tag):
                    v = sub.get(tag)
                    return v if v is not None else None

                et = num(sg(0x829A))
                if et is not None:
                    out["快门"] = f"1/{round(1 / et)}s" if 0 < et < 1 else f"{et:g}s"
                fn = num(sg(0x829D))
                if fn is not None:
                    out["光圈"] = f"f/{fn:.1f}"
                iso = sg(0x8827)
                if iso is not None:
                    out["ISO"] = str(iso)
                fl = num(sg(0x920A))
                if fl is not None:
                    out["焦距"] = f"{fl:.1f} mm"
                ev = num(sg(0x9204))
                if ev is not None:
                    out["曝光补偿"] = f"{ev:+.2g} EV"

            lens = g(0xA434)
            if lens:
                out["镜头"] = str(lens).strip()
    except Exception:
        pass
    return out
