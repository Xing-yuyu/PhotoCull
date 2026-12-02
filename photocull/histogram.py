"""RGB / 亮度直方图计算。"""
from __future__ import annotations

import numpy as np


def rgb_histogram(arr):
    """返回 (r, g, b) 三个长度 256 的计数数组。arr: HxWx3 uint8。"""
    if arr is None or arr.size == 0:
        return None
    r = np.bincount(arr[:, :, 0].ravel(), minlength=256).astype(np.int64)
    g = np.bincount(arr[:, :, 1].ravel(), minlength=256).astype(np.int64)
    b = np.bincount(arr[:, :, 2].ravel(), minlength=256).astype(np.int64)
    return r, g, b


def luminance_histogram(arr):
    """亮度直方图。"""
    if arr is None or arr.size == 0:
        return None
    y = (0.299 * arr[:, :, 0].astype(np.float32)
         + 0.587 * arr[:, :, 1].astype(np.float32)
         + 0.114 * arr[:, :, 2].astype(np.float32)).astype(np.uint8)
    return np.bincount(y.ravel(), minlength=256).astype(np.int64)


def clip_mask(arr, low=4, high=251):
    """返回 (shadow_mask, highlight_mask) 布尔数组：死黑/死白区域。"""
    if arr is None or arr.size == 0:
        return None, None
    y = (0.299 * arr[:, :, 0].astype(np.float32)
         + 0.587 * arr[:, :, 1].astype(np.float32)
         + 0.114 * arr[:, :, 2].astype(np.float32))
    return y < low, y > high
