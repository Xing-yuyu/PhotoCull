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
    DJI 等 Flat DNG：rawpy 读不到色彩矩阵（rgb_xyz_matrix 全 0），
    但 raw 数据本身已是线性 sRGB，直接归一化白电平 + sRGB gamma 即可。
    """
    if not HAS_RAWPY:
        raise RuntimeError("未安装 rawpy，无法解码 RAW")
    is_dng = Path(path).suffix.lower() == ".dng"
    with rawpy.imread(str(path)) as raw:
        # Flat DNG + 读不到色彩矩阵：raw 已是线性 sRGB
        if is_dng and raw.raw_type == rawpy.RawType.Flat:
            m = raw.rgb_xyz_matrix
            if m is None or np.allclose(np.asarray(m, dtype=np.float64), 0):
                arr = raw.postprocess(output_color=rawpy.ColorSpace.raw,
                                      no_auto_bright=True, output_bps=16)
                arr = arr.astype(np.float32) / max(1, raw.white_level)
                arr = np.maximum(arr, 0.0)
                arr = np.where(arr <= 0.0031308, 12.92 * arr,
                               1.055 * np.power(arr, 1.0 / 2.4) - 0.055)
                arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
                return np.ascontiguousarray(arr[:, :, :3])
        if is_dng and wb == "camera":
            # CinemaDNG 的 AsShotNeutral 常为 [1,1,1]，相机WB会偏绿，改用自动WB
            wb = "auto"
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
