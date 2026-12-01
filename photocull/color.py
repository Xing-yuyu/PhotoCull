"""ICC 色彩管理：把任意 PIL 图像转换为 8-bit sRGB numpy 数组。

首要保证色彩正确：嵌入 ICC 配置的图像（如 AdobeRGB/ProPhoto 的 JPEG/TIFF）
通过 LittleCMS2 (Pillow ImageCms) 精确转换到 sRGB；无配置的图像视为 sRGB。
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageCms

_srgb_profile = None


def _srgb_profile_obj():
    global _srgb_profile
    if _srgb_profile is None:
        _srgb_profile = ImageCms.createProfile("sRGB")
    return _srgb_profile


def _profile_mode(profile) -> str | None:
    cs = (getattr(profile, "xcolor_space", None) or "").strip()
    return {
        "RGB": "RGB",
        "CMYK": "CMYK",
        "GRAY": "L",
        "LAB": "LAB",
        "YCbCr": "YCbCr",
    }.get(cs)


def _to_uint8_rgb(arr: np.ndarray) -> np.ndarray:
    if arr.dtype == np.uint8:
        return arr
    if arr.dtype == np.uint16:
        return (arr >> 8).astype(np.uint8)
    if np.issubdtype(arr.dtype, np.floating):
        return np.clip(arr, 0, 255).astype(np.uint8)
    return np.clip(arr, 0, 255).astype(np.uint8)


def _normalize_rgb_array(img: Image.Image) -> np.ndarray:
    if img.mode == "RGB":
        return _to_uint8_rgb(np.asarray(img))
    if img.mode in ("RGBA", "LA", "PA"):
        rgba = img.convert("RGBA")
        arr = np.asarray(rgba)
        rgb = arr[:, :, :3].astype(np.float32)
        a = arr[:, :, 3:4].astype(np.float32) / 255.0
        return np.clip(rgb * a, 0, 255).astype(np.uint8)  # 黑底合成
    # P / CMYK(无配置) / I / F / 1 / L 等
    return _to_uint8_rgb(np.asarray(img.convert("RGB")))


def to_srgb_array(img: Image.Image, icc: bytes | None = None) -> np.ndarray:
    """返回 (H, W, 3) uint8 的 sRGB 数组。"""
    profile_bytes = icc if icc is not None else img.info.get("icc_profile")
    if profile_bytes:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(profile_bytes))
            mode = _profile_mode(src)
            im = img
            if mode and img.mode not in (mode, mode + "A", mode + "a"):
                im = img.convert(mode)
            out = ImageCms.profileToProfile(im, src, _srgb_profile_obj(),
                                            outputMode="RGB")
            arr = np.asarray(out)
            if arr.ndim == 3 and arr.shape[2] == 4:
                arr = arr[:, :, :3]
            return _to_uint8_rgb(arr)
        except Exception:
            pass
    return _normalize_rgb_array(img)
