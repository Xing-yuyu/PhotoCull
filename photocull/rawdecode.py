"""RAW 解码（libraw via rawpy）：支持 DNG/CR2/CR3/NEF/ARW/RAF 等。"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image

try:
    import rawpy  # type: ignore
    HAS_RAWPY = True
except Exception:  # pragma: no cover
    rawpy = None
    HAS_RAWPY = False


def load_raw_array(path: str, use_camera_wb: bool = True) -> np.ndarray:
    """解码 RAW 为 (H, W, 3) uint8 sRGB 数组。使用相机白平衡，色彩接近机内直出。"""
    if not HAS_RAWPY:
        raise RuntimeError("未安装 rawpy，无法解码 RAW")
    with rawpy.imread(str(path)) as raw:
        rgb = raw.postprocess(
            use_camera_wb=use_camera_wb,
            output_color=rawpy.ColorSpace.sRGB,
            gamma=(2.222, 4.5),
            no_auto_bright=True,
            output_bps=8,
            user_flip=0,
        )
        return np.ascontiguousarray(rgb[:, :, :3])


def load_raw_dimensions(path: str) -> tuple[int, int]:
    if not HAS_RAWPY:
        return (0, 0)
    with rawpy.imread(str(path)) as raw:
        return (raw.sizes.width, raw.sizes.height)


def load_raw_thumb_array(path: str) -> np.ndarray | None:
    """优先提取内嵌 JPEG 预览（快），失败返回 None。"""
    if not HAS_RAWPY:
        return None
    try:
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
        if thumb is None:
            return None
        if thumb.format == rawpy.ThumbFormat.JPEG:
            img = Image.open(io.BytesIO(thumb.data))
            return np.asarray(img.convert("RGB"))
    except Exception:
        return None
    return None
