"""视频探测与色彩正确的帧解码。

色彩是首要保证：
- 用 ffprobe 读取流的矩阵(color_space)、传递函数(color_transfer)、
  基色(color_primaries)、范围(color_range)、旋转等元数据。
- SDR 视频：PyAV 解码 + reformat(rgb24)，libswscale 依据帧元数据选对矩阵与范围。
- HDR 视频（PQ: smpte2084 / HLG: arib-std-b67）：FFmpeg CLI 的 zscale→linear
  + tonemap(hable) + zscale→bt709 链路做色调映射。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

def _ffmpeg_path(name: str) -> str:
    env = os.environ.get("PHOTOCULL_FFMPEG" if name == "ffmpeg" else "PHOTOCULL_FFPROBE")
    if env:
        return env
    import sys
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    cand = base / f"{name}.exe"
    if cand.exists():
        return str(cand)
    return shutil.which(name) or name


FFMPEG = _ffmpeg_path("ffmpeg")
FFPROBE = _ffmpeg_path("ffprobe")

PLAYBACK_MAX_WIDTH = int(os.environ.get("PHOTOCULL_PLAYBACK_MAX", "1920"))
POSTER_MAX_WIDTH = int(os.environ.get("PHOTOCULL_POSTER_MAX", "1280"))

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_MATRIX_OK = {"bt709", "bt470bg", "smpte170m", "smpte240m", "fcc",
              "bt2020nc", "bt2020c"}
_TRANSFER_OK = {"bt709", "bt470bg", "smpte170m", "smpte240m", "bt2020-10",
                "bt2020-12", "smpte2084", "arib-std-b67", "linear",
                "iec61966-2-1"}
_PRIMARIES_OK = {"bt709", "bt2020", "bt470bg", "smpte170m", "smpte240m"}


def _run(cmd, **kw):
    kw.setdefault("creationflags", _CREATE_NO_WINDOW)
    return subprocess.run(cmd, capture_output=True, **kw)


def _parse_fps(v) -> float:
    if not v:
        return 0.0
    try:
        if "/" in str(v):
            a, b = str(v).split("/")
            a, b = float(a), float(b)
            return a / b if b else 0.0
        return float(v)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _parse_rotation(side_data) -> int:
    if not side_data:
        return 0
    for sd in side_data:
        if sd.get("side_data_type") == "Display Matrix":
            r = int(round(sd.get("rotation", 0)))
            r %= 360
            if r < 0:
                r += 360
            # 归一化到 0/90/180/270
            r = int(round(r / 90.0)) * 90 % 360
            return r
    return 0


def _parse_sar(v) -> tuple[int, int]:
    """解析 sample_aspect_ratio（如 '4:3'），返回 (num, den)，默认 1:1。"""
    s = v.get("sample_aspect_ratio") if isinstance(v, dict) else v
    if not s:
        return 1, 1
    try:
        s = str(s).strip()
        if ":" in s:
            a, b = s.split(":", 1)
            num, den = int(a), int(b)
        elif "/" in s:
            a, b = s.split("/", 1)
            num, den = int(a), int(b)
        else:
            from fractions import Fraction
            fr = Fraction(float(s)).limit_denominator(10000)
            num, den = fr.numerator, fr.denominator
        if num > 0 and den > 0:
            return num, den
    except Exception:
        pass
    return 1, 1


def probe_video(path: str) -> dict:
    r = _run([FFPROBE, "-v", "error", "-print_format", "json",
              "-show_streams", "-show_format", str(path)])
    if r.returncode != 0:
        raise RuntimeError("ffprobe 读取失败：" +
                           r.stderr.decode("utf-8", "replace")[:200])
    data = json.loads(r.stdout.decode("utf-8", "replace"))
    v = None
    has_audio = False
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and v is None:
            v = s
        elif s.get("codec_type") == "audio":
            has_audio = True
    if v is None:
        raise RuntimeError("文件中没有视频流")
    fmt = data.get("format", {})
    width = int(v.get("width") or 0)
    height = int(v.get("height") or 0)
    fps = _parse_fps(v.get("avg_frame_rate") or v.get("r_frame_rate")) or 30.0
    try:
        duration = float(v.get("duration") or fmt.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    nb = v.get("nb_frames")
    nb_frames = int(nb) if nb is not None and str(nb).lstrip("-").isdigit() else 0
    transfer = v.get("color_transfer")
    is_hdr = transfer in ("smpte2084", "arib-std-b67")
    sar_num, sar_den = _parse_sar(v)
    return {
        "path": str(path), "width": width, "height": height,
        "pix_fmt": v.get("pix_fmt"), "codec": v.get("codec_name"),
        "color_space": v.get("color_space"),
        "color_transfer": transfer,
        "color_primaries": v.get("color_primaries"),
        "color_range": v.get("color_range"),
        "fps": fps, "duration": duration, "nb_frames": nb_frames,
        "rotation": _parse_rotation(v.get("side_data_list")),
        "is_hdr": is_hdr,
        "has_audio": has_audio,
        "sar_num": sar_num, "sar_den": sar_den,
    }


def output_size(meta: dict, max_width: int | None = None) -> tuple[int, int]:
    w, h = meta["width"], meta["height"]
    # 像素宽高比（SAR）校正：非方形像素 → 换算显示宽度（如 1440x1080 SAR4:3 → 1920x1080）
    sar = meta.get("sar_num", 1) / max(1, meta.get("sar_den", 1))
    if abs(sar - 1.0) > 1e-4:
        w = max(2, round(w * sar))
    if max_width and w > max_width:
        h = max(2, round(h * max_width / w))
        h -= h % 2
        w = max_width - (max_width % 2)
    return w, h


def build_color_filter(meta: dict, max_width: int | None = None) -> str:
    """返回以 zscale 为核心的色彩转换滤镜链，末尾 pack 为 rgb24。"""
    rin = ("pc" if meta.get("color_range") in ("pc", "full", "jpeg") else "tv")

    matrix = meta.get("color_space")
    min_ = matrix if matrix in _MATRIX_OK else (
        "bt2020nc" if (meta.get("is_hdr") or
                      meta.get("color_transfer") in ("bt2020-10", "bt2020-12"))
        else ("bt709" if (meta.get("height") or 1080) >= 720 else "bt470bg"))

    transfer = meta.get("color_transfer")
    tin = transfer if transfer in _TRANSFER_OK else "bt709"

    primaries = meta.get("color_primaries")
    pin = primaries if primaries in _PRIMARIES_OK else (
        "bt2020" if min_ in ("bt2020nc", "bt2020c") else "bt709")

    size = ""
    tw, th = output_size(meta, max_width)
    if (tw, th) != (meta["width"], meta["height"]):
        # 需要 SAR 校正或缩放：显式指定目标宽高（zscale 的 h=-2 会保持原比例，无法拉伸 SAR）
        size = f"w={tw}:h={th}:"

    if meta.get("is_hdr"):
        # HDR -> 线性 bt709 -> 色调映射 -> bt709 sRGB
        return (f"zscale={size}rin={rin}:min={min_}:tin={tin}:pin={pin}"
                f":t=linear:m=bt709:p=bt709:r=full,"
                f"tonemap=hable,"
                f"zscale=tin=linear:min=bt709:pin=bt709"
                f":t=bt709:m=bt709:p=bt709:r=full,format=rgb24")
    return (f"zscale={size}rin={rin}:min={min_}:tin={tin}:pin={pin}"
            f":r=full:m=bt709:t=bt709:p=bt709,format=rgb24")


def _read_rgb_bytes_cli(path, meta, start_time, max_width=None):
    """启动一个顺序解码进程，返回 (proc, w, h, frame_bytes)。"""
    vf = build_color_filter(meta, max_width)
    cmd = [FFMPEG, "-v", "error", "-hwaccel", "auto", "-ss", f"{start_time:.4f}",
           "-i", str(path), "-an", "-sn", "-dn", "-vf", vf, "-f", "rawvideo",
           "-pix_fmt", "rgb24", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL,
                            creationflags=_CREATE_NO_WINDOW)
    w, h = output_size(meta, max_width)
    return proc, w, h, w * h * 3


def _apply_display_size(arr, meta, max_width=None):
    """把解码出的 RGB 数组调整到 SAR 校正 + 缩放后的显示尺寸。"""
    tw, th = output_size(meta, max_width)
    h, w = arr.shape[:2]
    if w == tw and h == th:
        return arr
    from PIL import Image
    img = Image.fromarray(arr)
    img = img.resize((tw, th), Image.LANCZOS)
    return np.asarray(img)


def decode_frame_pyav(path, meta, t, max_width=None) -> np.ndarray | None:
    """SDR：PyAV 精确 seek 并解码单帧，返回 (H, W, 3) uint8 sRGB 数组。"""
    import av
    try:
        c = av.open(str(path))
        vs = c.streams.video[0]
        tb = float(vs.time_base)
        c.seek(int(t / tb), stream=vs)
        for frame in c.decode(vs):
            arr = frame.reformat(format="rgb24").to_ndarray(format="rgb24")
            arr = np.ascontiguousarray(arr).copy()
            arr = _apply_display_size(arr, meta, max_width)
            c.close()
            return arr
        c.close()
    except Exception:
        return None
    return None


def decode_frame_cli(path, meta, t, max_width=None) -> np.ndarray | None:
    """HDR：FFmpeg CLI 单帧（zscale+tonemap）。"""
    vf = build_color_filter(meta, max_width)
    cmd = [FFMPEG, "-v", "error", "-hwaccel", "auto", "-ss", f"{t:.4f}",
           "-i", str(path), "-frames:v", "1", "-an", "-sn", "-dn", "-vf", vf,
           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    r = _run(cmd)
    if r.returncode != 0:
        return None
    w, h = output_size(meta, max_width)
    need = w * h * 3
    data = r.stdout[:need]
    if len(data) < need:
        return None
    return np.frombuffer(data, dtype=np.uint8).reshape(h, w, 3)


def decode_single_frame(path, meta, t, max_width=None) -> np.ndarray | None:
    """解码单帧（SDR 精确 seek；HDR 走 CLI）。"""
    if meta.get("is_hdr"):
        return decode_frame_cli(path, meta, t, max_width)
    return decode_frame_pyav(path, meta, t, max_width)


def iter_frames(path, meta, start_time=0.0, max_width=None):
    """顺序产出 (pts_seconds, rgb_uint8_array)。

    统一走 FFmpeg CLI（-hwaccel auto 自动选 GPU/CPU），用关键帧索引精确定位，
    跳过 start_time 之前的帧，避免暂停/跳转后回帧。
    """
    kf = _keyframe_before(meta, start_time)
    proc, w, h, fbytes = _read_rgb_bytes_cli(path, meta, kf, max_width)
    fps = meta.get("fps") or 30.0
    i = 0
    try:
        while True:
            chunk = proc.stdout.read(fbytes)
            if len(chunk) < fbytes:
                break
            pts = kf + i / fps
            if pts >= start_time - 0.0005:
                arr = np.frombuffer(chunk, dtype=np.uint8).reshape(h, w, 3).copy()
                yield (pts, arr)
            i += 1
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


_keyframe_cache: dict = {}


def _build_keyframes(path) -> list:
    import av
    kfs = [0.0]
    try:
        c = av.open(str(path))
        vs = c.streams.video[0]
        tb = float(vs.time_base)
        for pkt in c.demux(vs):
            if pkt.is_keyframe and pkt.pts is not None:
                kfs.append(pkt.pts * tb)
        c.close()
    except Exception:
        pass
    return sorted(set(round(k, 4) for k in kfs))


def _keyframe_before(meta, t: float) -> float:
    path = meta["path"]
    kfs = _keyframe_cache.get(path)
    if kfs is None:
        kfs = _build_keyframes(path)
        _keyframe_cache[path] = kfs
    best = 0.0
    for k in kfs:
        if k <= t:
            best = k
        else:
            break
    return best
