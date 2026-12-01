"""视频播放器（基于时钟的播放控制，色彩正确解码交给 video 模块）。

- 后台线程顺序解码，帧放入有界缓冲；UI 定时器按主时钟以倍速消费。
- 暂停/跳转通过「代数」(generation) 取消正在进行的解码，避免陈旧帧。
- 单帧（暂停态精确定位 / 逐帧）在独立后台线程中解码，不阻塞 UI。
"""
from __future__ import annotations

import threading
import time
from collections import deque

from PySide6.QtCore import QObject, QTimer, Signal

from . import video
from .imgutil import np_to_qimage

MAX_FRAMES = 8


class VideoPlayer(QObject):
    frameReady = Signal(object)      # QImage
    positionChanged = Signal(float)  # 秒
    stateChanged = Signal(bool)      # 是否播放中
    ended = Signal()
    errorOccurred = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._meta = None
        self._gen = 0
        self._cv = threading.Condition()
        self._frames: deque = deque()
        self._eof = False
        self._timer = QTimer(self)
        self._timer.setInterval(20)
        self._timer.timeout.connect(self._on_tick)
        self._playing = False
        self._speed = 1.0
        self._current = 0.0
        self._frame_dur = 1.0 / 30.0
        self._last = None  # QImage
        self._clock_wall = 0.0
        self._clock_pts = 0.0

    # ---------------- 公共接口 ----------------
    def load(self, meta, poster=None):
        """载入新视频（不自动播放）。poster 为可选的首帧预览 QImage。"""
        self._cancel_playback()
        self._meta = meta
        self._frame_dur = 1.0 / max(0.001, meta.get("fps") or 30.0)
        self._current = 0.0
        self._speed = 1.0
        self._last = poster
        if poster is not None:
            self.frameReady.emit(poster)
        self.positionChanged.emit(0.0)
        self.stateChanged.emit(False)

    def play(self):
        if not self._meta or self._playing:
            return
        self._playing = True
        self._start_clock()
        self._start_stream(self._current)
        self._timer.start()
        self.stateChanged.emit(True)

    def pause(self):
        if not self._playing:
            return
        self._playing = False
        self._timer.stop()
        self._cancel_playback()
        self.stateChanged.emit(False)

    def toggle(self):
        self.pause() if self._playing else self.play()

    def seek(self, t, keep_playing=None):
        if not self._meta:
            return
        t = max(0.0, min(t, self._meta.get("duration") or t))
        self._current = t
        self.positionChanged.emit(t)
        if keep_playing is None:
            keep_playing = self._playing
        # 取消旧解码，避免旧位置的帧串入新画面（修复播放中跳转闪错帧）
        self._cancel_playback()
        if keep_playing:
            self._start_clock()
            self._start_stream(t)
            self._timer.start()
        else:
            self._start_single_frame(t)

    def step(self, frames: int):
        """逐帧（正/负）。"""
        if not self._meta:
            return
        self._playing = False
        self._timer.stop()
        self._cancel_playback()  # 取消旧解码，避免逐帧乱序闪帧
        t = self._current + frames * self._frame_dur
        self._current = max(0.0, min(t, self._meta.get("duration") or t))
        self.positionChanged.emit(self._current)
        self._start_single_frame(self._current)
        self.stateChanged.emit(False)

    def set_speed(self, mult: float):
        self._speed = max(0.05, min(16.0, mult))
        if self._playing:
            self._start_clock()

    def speed(self) -> float:
        return self._speed

    def is_playing(self) -> bool:
        return self._playing

    def position(self) -> float:
        return self._current

    def current_image(self):
        return self._last

    def stop(self):
        """彻底停止并释放。"""
        self._playing = False
        self._timer.stop()
        self._cancel_playback()
        self._meta = None

    # ---------------- 内部：时钟 ----------------
    def _start_clock(self):
        self._clock_wall = time.monotonic()
        self._clock_pts = self._current

    def _on_tick(self):
        if not self._playing:
            return
        expected = self._clock_pts + (time.monotonic() - self._clock_wall) * self._speed
        got = None
        eof = False
        with self._cv:
            while self._frames and self._frames[0][0] <= expected:
                got = self._frames.popleft()
            eof = (not self._frames) and self._eof
            self._cv.notify()
        if got is not None:
            pts, arr = got
            img = np_to_qimage(arr)
            self._last = img
            self._current = pts
            self.frameReady.emit(img)
            self.positionChanged.emit(pts)
        if eof:
            self._on_eof()

    def _on_eof(self):
        self._playing = False
        self._timer.stop()
        self.stateChanged.emit(False)
        self.ended.emit()

    # ---------------- 内部：解码线程 ----------------
    def _cancel_playback(self):
        self._gen += 1
        with self._cv:
            self._frames.clear()
            self._eof = False
            self._cv.notify_all()

    def _put_frame(self, item, gen):
        with self._cv:
            while gen == self._gen and len(self._frames) >= MAX_FRAMES:
                self._cv.wait(timeout=0.2)
            if gen != self._gen:
                return False
            self._frames.append(item)
            self._cv.notify()
        return True

    def _start_stream(self, start_time):
        if not self._meta:
            return
        gen = self._gen
        meta = self._meta
        with self._cv:
            self._eof = False

        def run():
            it = video.iter_frames(meta["path"], meta, start_time,
                                   video.PLAYBACK_MAX_WIDTH)
            try:
                for pts, arr in it:
                    if gen != self._gen:
                        return
                    if not self._put_frame((pts, arr), gen):
                        return
                if gen == self._gen:
                    with self._cv:
                        self._eof = True
                        self._cv.notify()
            except Exception as e:
                if gen == self._gen:
                    self.errorOccurred.emit(str(e))
            finally:
                try:
                    it.close()
                except Exception:
                    pass

        threading.Thread(target=run, daemon=True).start()

    def _start_single_frame(self, t):
        if not self._meta:
            return
        gen = self._gen
        meta = self._meta

        def run():
            try:
                arr = video.decode_single_frame(meta["path"], meta, t)
                if arr is not None and gen == self._gen:
                    img = np_to_qimage(arr)
                    self._last = img
                    self.frameReady.emit(img)
            except Exception as e:
                if gen == self._gen:
                    self.errorOccurred.emit(str(e))

        threading.Thread(target=run, daemon=True).start()
