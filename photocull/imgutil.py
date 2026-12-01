"""numpy 数组 <-> QImage 转换。"""
from __future__ import annotations

import numpy as np
from PySide6.QtGui import QImage


def np_to_qimage(arr: np.ndarray) -> QImage:
    """把 (H, W, 3) uint8 RGB 数组转为 QImage（深拷贝，自持有内存）。"""
    arr = np.ascontiguousarray(arr)
    if arr.ndim == 2:
        arr = np.repeat(arr[:, :, None], 3, axis=2)
    if arr.ndim == 3 and arr.shape[2] == 4:
        arr = arr[:, :, :3]
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError(f"不支持的数组形状: {arr.shape}")
    h, w = arr.shape[:2]
    data = arr.tobytes()
    img = QImage(data, w, h, w * 3, QImage.Format_RGB888)
    return img.copy()


def qimage_nbytes(img: QImage) -> int:
    if img.isNull():
        return 0
    return img.sizeInBytes()
