"""媒体条目数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import formats


@dataclass
class FileItem:
    path: str
    category: str = field(default="unknown")

    def __post_init__(self):
        if self.category == "unknown":
            self.category = formats.category(self.path)
        p = Path(self.path)
        self.name = p.name
        self.dir = str(p.parent)

    @property
    def is_video(self) -> bool:
        return self.category == "video"

    @property
    def is_raw(self) -> bool:
        return self.category == "raw"

    def label(self) -> str:
        kind = {"video": "视频", "raw": "RAW", "image": "图片"}.get(
            self.category, "未知")
        return f"[{kind}] {self.name}"
