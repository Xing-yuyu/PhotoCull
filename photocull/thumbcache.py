"""磁盘缩略图缓存：按 路径+mtime+size 生成 key，PNG 存储，下次秒开。"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from PySide6.QtGui import QImage

from .settings import THUMB_DIR

_lock = threading.Lock()


def key_for(path, stat) -> str:
    s = f"{path}|{stat.st_mtime_ns}|{stat.st_size}"
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def thumb_file(path, stat, cache_dir=THUMB_DIR) -> Path:
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / (key_for(path, stat) + ".png")


def load(path, stat, cache_dir=THUMB_DIR) -> QImage | None:
    try:
        f = thumb_file(path, stat, cache_dir)
        if f.exists() and f.stat().st_size > 0:
            img = QImage(str(f))
            if not img.isNull():
                return img
    except Exception:
        pass
    return None


def save(path, stat, img: QImage, cache_dir=THUMB_DIR):
    try:
        f = thumb_file(path, stat, cache_dir)
        with _lock:
            img.save(str(f), "PNG")
    except Exception:
        pass
