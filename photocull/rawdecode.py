"""RAW 解码（libraw via rawpy）：支持 DNG/CR2/CR3/NEF/ARW/RAF 等。"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import rawpy  # type: ignore
    HAS_RAWPY = True
except Exception:  # pragma: no cover
    rawpy = None
    HAS_RAWPY = False


def load_raw_array(path: str, wb: str = "camera") -> np.ndarray:
    """解码 RAW 为 (H, W, 3) uint8 sRGB 数组。

    wb: "camera" 相机白平衡 / "auto" 自动（灰世界）/ "daylight" 日光。
    注意：DJI Flat DNG 的完整解码色彩待校准（libraw 读不到其色彩矩阵），
    显示层暂用内嵌 JPEG 预览（见 imageload.load_image）。
    """
    if not HAS_RAWPY:
        raise RuntimeError("未安装 rawpy，无法解码 RAW")
    is_dng = Path(path).suffix.lower() == ".dng"
    if is_dng and wb == "camera":
        # CinemaDNG 的 AsShotNeutral 常为 [1,1,1]，相机WB会偏绿，改用自动WB
        wb = "auto"
    with rawpy.imread(str(path)) as raw:
        rgb = raw.postprocess(
            use_camera_wb=(wb == "camera"),
            use_auto_wb=(wb == "auto"),
            output_color=rawpy.ColorSpace.sRGB,
            gamma=(2.222, 4.5),
            no_auto_bright=(not is_dng),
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
