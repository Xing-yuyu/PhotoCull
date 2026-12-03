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

_XYZ2SRGB = np.array([
    [3.2404542, -1.5371385, -0.4985314],
    [-0.9692660, 1.8760108, 0.0415560],
    [0.0556434, -0.2040259, 1.0572252],
])


def _srgb_gamma(x: np.ndarray) -> np.ndarray:
    x = np.maximum(x, 0.0)
    return np.where(x <= 0.0031308, 12.92 * x,
                    1.055 * np.power(x, 1.0 / 2.4) - 0.055)


def _dng_cam_to_srgb_matrix(path) -> np.ndarray | None:
    """读 DNG 的 ColorMatrix2/1，构造 camera(已WB)->sRGB 的 3x3 矩阵。

    DJI 等 Flat DNG：libraw 读不到色彩矩阵(rgb_xyz_matrix=0)，但 raw 数据
    已经做过白平衡（中性），因此只需套色彩矩阵、不再乘 WB。
    """
    try:
        with Image.open(path) as img:
            t = img.tag_v2
            cm = t.get(50722) or t.get(50721)  # ColorMatrix2 优先
            if not cm or len(cm) != 9:
                return None
            cm = np.array(cm, dtype=np.float64).reshape(3, 3)
    except Exception:
        return None
    try:
        P = np.linalg.inv(cm)
        w = P @ np.array([1.0, 1.0, 1.0])
        # CM2 校准光源通常为 D65；缩放使中性映射为白点
        white = np.array([0.95047, 1.0, 1.08883])
        P = np.diag(white / w) @ P
        return (_XYZ2SRGB @ P).astype(np.float32)
    except Exception:
        return None


def _dng_manual_decode(path, raw) -> np.ndarray | None:
    """Flat DNG 手动色彩管线：归一化白电平 -> 套矩阵 -> 自动亮度 -> sRGB gamma。"""
    M = _dng_cam_to_srgb_matrix(path)
    if M is None:
        return None
    arr = raw.postprocess(output_color=rawpy.ColorSpace.raw,
                          no_auto_bright=True, output_bps=16)
    if arr.ndim != 3 or arr.shape[2] < 3:
        return None
    arr = arr[:, :, :3].astype(np.float32) / float(max(1, raw.white_level))
    arr = np.clip(arr, 0.0, None)
    h, w, _ = arr.shape
    arr = (arr.reshape(-1, 3) @ M.T).reshape(h, w, 3)
    # 自动亮度：绿通道 99 百分位缩放到 ~0.95，匹配相机 JPEG 观感
    pv = float(np.percentile(arr[:, :, 1], 99.0))
    scale = float(np.clip(0.95 / max(pv, 1e-6), 0.25, 16.0))
    arr = _srgb_gamma(arr * scale)
    return np.clip(arr * 255.0, 0, 255).astype(np.uint8)


def load_raw_array(path: str, wb: str = "camera") -> np.ndarray:
    """解码 RAW 为 (H, W, 3) uint8 sRGB 数组。

    wb: "camera" 相机白平衡 / "auto" 自动（灰世界）/ "daylight" 日光。
    """
    if not HAS_RAWPY:
        raise RuntimeError("未安装 rawpy，无法解码 RAW")
    is_dng = Path(path).suffix.lower() == ".dng"
    with rawpy.imread(str(path)) as raw:
        if is_dng and raw.raw_type == rawpy.RawType.Flat:
            m = raw.rgb_xyz_matrix
            if m is None or np.allclose(np.asarray(m, dtype=np.float64), 0):
                out = _dng_manual_decode(path, raw)
                if out is not None:
                    return np.ascontiguousarray(out)
        if is_dng and wb == "camera":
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
