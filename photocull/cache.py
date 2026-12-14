"""内存缓存 + 后台预加载器。

为保证快速切换，提前把相邻的照片解码到内存，把相邻视频的首帧（poster）解码好；
缓存带内存上限的 LRU 淘汰。
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict
from queue import PriorityQueue

from PySide6.QtCore import QObject, Signal

from . import formats, imageload, thumbcache, video
from .imgutil import np_to_qimage, qimage_nbytes


class ImageCache:
    def __init__(self, budget_bytes=None):
        """budget_bytes 为 None 表示内存无限制（默认）。"""
        self.budget = budget_bytes
        self._store: OrderedDict[str, object] = OrderedDict()
        self._used = 0

    @property
    def used_bytes(self) -> int:
        return self._used

    @property
    def count(self) -> int:
        return len(self._store)

    def get(self, path):
        img = self._store.get(path)
        if img is not None:
            self._store.move_to_end(path)
        return img

    def contains(self, path) -> bool:
        return path in self._store

    def put(self, path, img):
        n = qimage_nbytes(img) or 0
        if path in self._store:
            self._store.pop(path)
            self._used -= n
        self._store[path] = img
        self._used += n
        if self.budget is not None:
            while self._used > self.budget and len(self._store) > 1:
                _, old = self._store.popitem(last=False)
                self._used -= qimage_nbytes(old) or 0

    def remove(self, path):
        if path in self._store:
            img = self._store.pop(path)
            self._used -= qimage_nbytes(img) or 0

    def clear(self):
        self._store.clear()
        self._used = 0

    def prune(self, keep):
        """清理不在 keep 集合中的缓存项（用于释放预加载范围外的内存）。"""
        for path in list(self._store.keys()):
            if path not in keep:
                self.remove(path)

    def keys(self):
        return list(self._store.keys())


class Preloader(QObject):
    imageReady = Signal(str, object, object)  # path, QImage, info
    thumbReady = Signal(str, object)   # path, QImage（胶片条小图）
    posterReady = Signal(str, object)  # path, QImage（视频首帧）
    failed = Signal(str, str)          # path, error

    def __init__(self, cache: ImageCache, meta_cache: dict, parent=None):
        super().__init__(parent)
        self._cache = cache
        self._meta_cache = meta_cache
        self._q: PriorityQueue = PriorityQueue()
        self._wanted: set[str] = set()
        self._lock = threading.Lock()
        self._seq = 0
        self._stop_evt = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_evt.set()
        try:
            self._q.put((-1, 0, "__stop__", None))
        except Exception:
            pass
        self._thread.join(timeout=1.5)

    def set_wanted(self, paths):
        with self._lock:
            self._wanted = set(paths)

    def submit_image(self, priority: int, path):
        self._seq += 1
        self._q.put((priority, self._seq, "image", str(path)))

    def submit_thumb(self, priority: int, path):
        self._seq += 1
        self._q.put((priority, self._seq, "thumb", str(path)))

    def submit_poster(self, priority: int, path):
        self._seq += 1
        self._q.put((priority, self._seq, "poster", str(path)))

    def _meta(self, path):
        m = self._meta_cache.get(path)
        if m is None:
            m = video.probe_video(path)
            self._meta_cache[path] = m
        return m

    @staticmethod
    def _stat(path):
        try:
            return os.stat(path)
        except OSError:
            return None

    def _run(self):
        while True:
            pri, _seq, kind, path = self._q.get()
            if kind == "__stop__" or self._stop_evt.is_set():
                break
            if pri > 0:
                # 预加载邻居（priority>0）受 wanted 门控；当前项（priority 0）始终处理
                with self._lock:
                    if path not in self._wanted:
                        continue
            try:
                if kind == "image":
                    if self._cache.contains(path):
                        continue
                    # RAW：先发内嵌 JPEG 预览（快速），后台再解码完整 RAW
                    if formats.is_raw(path):
                        fast = imageload.load_raw_preview(path)
                        if fast is not None:
                            self.imageReady.emit(path, fast,
                                                 {"preview": True, "category": "raw"})
                    img, info = imageload.load_image(path)
                    if img is not None:
                        self._cache.put(path, img)
                        self.imageReady.emit(path, img, info)
                    else:
                        self.failed.emit(path, info.get("error", "解码失败"))
                elif kind == "thumb":
                    stat = self._stat(path)
                    cached = thumbcache.load(path, stat) if stat else None
                    if cached is not None:
                        self.thumbReady.emit(path, cached)
                        continue
                    if formats.category(path) == "video":
                        meta = self._meta(path)
                        arr = video.decode_single_frame(path, meta, 0.0, 256)
                        img = np_to_qimage(arr) if arr is not None else None
                    else:
                        img = imageload.load_thumbnail(path)
                    if img is not None:
                        self.thumbReady.emit(path, img)
                        if stat:
                            thumbcache.save(path, stat, img)
                elif kind == "poster":
                    meta = self._meta(path)
                    arr = video.decode_single_frame(path, meta, 0.0,
                                                    video.POSTER_MAX_WIDTH)
                    if arr is not None:
                        self.posterReady.emit(path, np_to_qimage(arr))
                    else:
                        self.failed.emit(path, "无法解码视频帧")
            except Exception as e:
                self.failed.emit(path, str(e))
