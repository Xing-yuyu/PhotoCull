"""文件格式识别与目录扫描。"""
from __future__ import annotations

import re
from pathlib import Path

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".tif", ".tiff", ".bmp",
    ".webp", ".gif", ".jp2", ".j2k", ".heic", ".heif", ".avif", ".ico",
    ".psd", ".tga",
}

RAW_EXTS = {
    ".raw", ".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf",
    ".sr2", ".raf", ".orf", ".rw2", ".pef", ".srw", ".x3f", ".rwl", ".fff",
    ".3fr", ".erf", ".mef", ".mos", ".kdc", ".dcr", ".mrw", ".iiq", ".rwz",
}

VIDEO_EXTS = {
    ".avi", ".mov", ".mp4", ".m4v", ".mts", ".m2ts", ".m2t", ".ts", ".mkv",
    ".wmv", ".mpg", ".mpeg", ".mpe", ".webm", ".3gp", ".3g2", ".flv", ".vob",
    ".mxf", ".f4v", ".rm", ".rmvb", ".mod", ".tod",
}

VIEWABLE_IMAGE_EXTS = IMAGE_EXTS | RAW_EXTS


def category(path: str | Path) -> str:
    """返回 'video' / 'raw' / 'image' / 'unknown'。"""
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in RAW_EXTS:
        return "raw"
    if ext in IMAGE_EXTS:
        return "image"
    return "unknown"


def is_media(path: str | Path) -> bool:
    return category(path) in ("video", "raw", "image")


def is_raw(path: str | Path) -> bool:
    return category(path) == "raw"


def is_video(path: str | Path) -> bool:
    return category(path) == "video"


_NUM_RE = re.compile(r"(\d+)")


def natural_key(name: str):
    """自然排序：IMG_2 排在 IMG_10 之前。"""
    parts = _NUM_RE.split(name)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def scan_folder(root: str | Path, recursive: bool = False) -> list[Path]:
    """扫描目录中的可预览媒体文件，返回按自然排序的 Path 列表。"""
    root = Path(root)
    exts = VIEWABLE_IMAGE_EXTS | VIDEO_EXTS
    it = root.rglob("*") if recursive else root.glob("*")
    files = [p for p in it if p.is_file() and p.suffix.lower() in exts]
    files.sort(key=lambda p: natural_key(p.name))
    return files
