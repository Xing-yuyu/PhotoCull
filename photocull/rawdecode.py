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


def _srgb_to_lin(x: np.ndarray) -> np.ndarray:
    x = np.maximum(x, 0.0)
    return np.where(x <= 0.04045, x / 12.92,
                    np.power((x + 0.055) / 1.055, 2.4))


def _dng_manual_decode(path, raw) -> np.ndarray | None:
    """Flat DNG 手动色彩管线。

    固定用 DNG 的 ColorMatrix2（camera->sRGB，提供正确的饱和度），再对
    内嵌 JPEG（相机正确渲染）拟合 3 个对角白平衡增益，套到全分辨率 raw 上。
    只拟合 3 个增益（良态），不做病态的全 3x3 最小二乘，避免红变灰。
    """
    M = _dng_cam_to_srgb_matrix(path)
    if M is None:
        return None
    arr = raw.postprocess(output_color=rawpy.ColorSpace.raw,
                          no_auto_bright=True, output_bps=16)
    if arr.ndim != 3 or arr.shape[2] < 3:
        return None
    arr = arr[:, :, :3].astype(np.float32) / float(max(1, raw.white_level))
    arr = np.clip(arr, 0.0, None)
    H, W = arr.shape[:2]

    trim = None
    jpeg = load_raw_thumb_array(path)
    if jpeg is not None and jpeg.shape[0] > 2 and jpeg.shape[1] > 2:
        try:
            th, tw = jpeg.shape[:2]
            ys = np.clip((np.arange(th) * (H / th)).astype(int), 0, H - 1)
            xs = np.clip((np.arange(tw) * (W / tw)).astype(int), 0, W - 1)
            Xs = arr[np.ix_(ys, xs)].reshape(-1, 3)
            Ys = _srgb_to_lin(jpeg.astype(np.float32) / 255.0).reshape(-1, 3)
            Zs = Xs @ M.T
            trim = np.array([
                float(np.dot(Ys[:, k], Zs[:, k]) / max(float(np.dot(Zs[:, k], Zs[:, k])), 1e-6))
                for k in range(3)
            ], dtype=np.float32)
            if not np.all(np.isfinite(trim)) or float(np.abs(trim).max()) > 1e4:
                trim = None
        except Exception:
            trim = None

    out = (arr.reshape(-1, 3) @ M.T).reshape(H, W, 3)
    if trim is not None:
        out = out * trim
    else:
        # 回退：自动亮度
        pv = float(np.percentile(out[:, :, 1], 99.0))
        out = out * float(np.clip(0.95 / max(pv, 1e-6), 0.25, 16.0))
    out = _srgb_gamma(np.clip(out, 0.0, None))
    return np.clip(out * 255.0, 0, 255).astype(np.uint8)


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
