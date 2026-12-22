"""媒体条目数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import formats


@dataclass
class FileItem:
    path: str
    category: str = field(default="unknown")
    date: float | None = field(default=None)  # 拍摄时间（epoch 秒），未知为 None

    def __post_init__(self):
        if self.category == "unknown":
            self.category = formats.category(self.path)
        p = Path(self.path)
        self.name = p.name
        self.dir = str(p.parent)
        self.size = 0
        try:
            # 网络共享盘（UNC）上 stat 可能因网络波动失败，容错处理
            self.size = p.stat().st_size
        except OSError:
            self.size = 0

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
