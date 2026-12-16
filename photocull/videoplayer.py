"""视频播放器（基于时钟的播放控制，色彩正确解码交给 video 模块）。

- 后台线程顺序解码，帧放入有界缓冲；UI 定时器按主时钟以倍速消费。
- 暂停/跳转通过「代数」(generation) 取消正在进行的解码，避免陈旧帧。
- 单帧（暂停态精确定位 / 逐帧）在独立后台线程中解码，不阻塞 UI。
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from collections import deque

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from . import video
from .imgutil import np_to_qimage

MAX_FRAMES = 8
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _atempo_chain(speed: float) -> str:
    """atempo 滤波链：变速不变调（音高不变）。1x 时返回空串（跳过 atempo）。"""
    speed = max(0.05, min(16.0, speed))
    if abs(speed - 1.0) < 0.01:
        return ""
    parts = []
    s = speed
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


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
        # 音频
        self._audio_sink = None
        self._audio_io = None
        self._audio_proc = None
        self._audio_thread = None
        self._audio_gen = 0
        self._audio_suspended = False

    # ---------------- 公共接口 ----------------
    def load(self, meta, poster=None):
        """载入新视频（不自动播放）。poster 为可选的首帧预览 QImage。"""
        self._cancel_playback()
        self._stop_audio()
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
        if self._audio_suspended and self._audio_sink is not None:
            # 暂停后恢复：直接继续声卡，避免重新启动 ffmpeg 造成的延迟
            try:
                self._audio_sink.resume()
            except Exception:
                self._start_audio(self._current)
            self._audio_suspended = False
        else:
            self._start_audio(self._current)
        self._timer.start()
        self.stateChanged.emit(True)

    def pause(self):
        if not self._playing:
            return
        self._playing = False
        self._timer.stop()
        # 精确记录暂停位置，避免继续播放时回帧
        self._current = self._expected_position()
        self._cancel_playback()
        self._suspend_audio()
        self.stateChanged.emit(False)

    def _expected_position(self) -> float:
        return self._clock_pts + (time.monotonic() - self._clock_wall) * self._speed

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
        self._stop_audio()
        if keep_playing:
            self._start_clock()
            self._start_stream(t)
            self._start_audio(t)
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
        self._stop_audio()
        t = self._current + frames * self._frame_dur
        self._current = max(0.0, min(t, self._meta.get("duration") or t))
        self.positionChanged.emit(self._current)
        self._start_single_frame(self._current)
        self.stateChanged.emit(False)

    def set_speed(self, mult: float):
        self._speed = max(0.05, min(16.0, mult))
        if self._playing:
            self._start_clock()
            self._start_audio(self._current)  # 重启音频以匹配新速度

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
        self._stop_audio()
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
        self._stop_audio()
        self.stateChanged.emit(False)
        self.ended.emit()
        # 播放结束回到头部
        self._current = 0.0
        self.positionChanged.emit(0.0)
        self._start_single_frame(0.0)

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

    # ---------------- 音频 ----------------
    def _start_audio(self, start_time):
        self._stop_audio()
        meta = self._meta
        if not meta or not meta.get("has_audio") or meta.get("is_hdr"):
            return
        try:
            from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        except Exception:
            return
        dev = QMediaDevices.defaultAudioOutput()
        if dev is None or dev.isNull():
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Int16)
        try:
            sink = QAudioSink(dev, fmt)
        except Exception:
            return
        sink.setBufferSize(192000)  # 约 1 秒缓冲
        io = sink.start()
        if io is None:
            return
        self._audio_sink = sink
        self._audio_io = io
        gen = self._audio_gen
        af = _atempo_chain(self._speed)

        def run():
            cmd = [video.FFMPEG, "-v", "error", "-ss", f"{start_time:.4f}",
                   "-i", meta["path"], "-vn", "-sn", "-dn"]
            if af:
                cmd += ["-af", af]
            cmd += ["-f", "s16le", "-ac", "2", "-ar", "48000", "pipe:1"]
            proc = None
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL,
                                        stdin=subprocess.DEVNULL,
                                        creationflags=_NO_WINDOW)
                self._audio_proc = proc
                # 独立线程：边读 ffmpeg 输出边写入声卡，声卡按 48kHz 自然节流，
                # 不受 UI 线程抖动影响，避免周期欠载卡顿。
                while gen == self._audio_gen:
                    chunk = proc.stdout.read(16384)
                    if not chunk:
                        break
                    off = 0
                    while off < len(chunk) and gen == self._audio_gen:
                        try:
                            n = io.write(chunk[off:off + 8192])
                        except Exception:
                            return
                        if n is None or n <= 0:
                            time.sleep(0.002)
                            continue
                        off += n
            except Exception:
                pass
            finally:
                if proc is not None:
                    try:
                        proc.terminate()
                    except Exception:
                        pass

        self._audio_thread = threading.Thread(target=run, daemon=True)
        self._audio_thread.start()

    def _suspend_audio(self):
        """暂停时挂起声卡（保留音频管线与缓冲），恢复时用 resume() 立即出声。"""
        try:
            if self._audio_sink is not None:
                self._audio_sink.suspend()
                self._audio_suspended = True
        except Exception:
            pass

    def _stop_audio(self):
        self._audio_gen += 1  # 使旧音频线程失效
        self._audio_suspended = False
        proc = self._audio_proc
        self._audio_proc = None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            if self._audio_sink is not None:
                self._audio_sink.stop()
        except Exception:
            pass
        # 等待 writer 线程退出，避免 QAudioSink 内部线程被销毁时仍在运行
        th = self._audio_thread
        self._audio_thread = None
        if th is not None and th is not threading.current_thread():
            try:
                th.join(timeout=1.0)
            except Exception:
                pass
        self._audio_sink = None
        self._audio_io = None
