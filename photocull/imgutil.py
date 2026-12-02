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


def qimage_to_array(img: QImage) -> np.ndarray:
    """QImage -> (H, W, 3) uint8 RGB 数组（深拷贝）。"""
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    buf = img.constBits()
    raw = np.frombuffer(buf, dtype=np.uint8) if buf is not None else None
    if raw is None:
        # 回退：通过 save 到内存再读
        from PySide6.QtCore import QBuffer, QIODevice
        ba = QBuffer()
        ba.open(QIODevice.WriteOnly)
        img.save(ba, "BMP")
        data = bytes(ba.data())
        import io
        from PIL import Image as _PILImage
        return np.asarray(_PILImage.open(io.BytesIO(data)).convert("RGB"))
    arr = raw.reshape(h, bpl)[:, :w * 3].reshape(h, w, 3)
    return np.ascontiguousarray(arr).copy()
