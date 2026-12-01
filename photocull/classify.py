"""快速分类：将文件移动到 废片 / 非正式 / 可用 三个同目录子文件夹。"""
from __future__ import annotations

import shutil
from pathlib import Path

# 按键编号 -> 分类键
CLASS_KEYS = {1: "waste", 2: "informal", 3: "usable"}

# 分类键 -> 文件夹名
DEFAULT_NAMES = {
    "waste": "废片",
    "informal": "非正式",
    "usable": "可用",
}


class Classifier:
    """负责文件移动与撤销，不负责界面列表状态。"""

    def __init__(self, names: dict | None = None):
        self.names = dict(DEFAULT_NAMES)
        if names:
            self.names.update(names)
        self.history: list[dict] = []  # {"src": str, "dst": str}

    def folder_name(self, key: str) -> str:
        return self.names.get(key, key)

    def target_dir(self, src_path: str | Path, key: str) -> Path:
        src = Path(src_path)
        return src.parent / self.folder_name(key)

    def _unique(self, dest: Path) -> Path:
        if not dest.exists():
            return dest
        stem, suffix = dest.stem, dest.suffix
        i = 1
        while True:
            cand = dest.with_name(f"{stem}_{i}{suffix}")
            if not cand.exists():
                return cand
            i += 1

    def move_to(self, src_path: str | Path, key: str):
        """移动文件到分类文件夹。返回 (新路径, 错误信息)。无操作时返回 (None, None)。"""
        src = Path(src_path)
        name = self.folder_name(key)
        if src.parent.name == name:
            return None, None  # 已在目标文件夹
        try:
            target_dir = src.parent / name
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = self._unique(target_dir / src.name)
            shutil.move(str(src), str(dest))
            self.history.append({"src": str(src), "dst": str(dest)})
            return str(dest), None
        except OSError as e:
            return None, str(e)

    def undo_last(self):
        """撤销最后一次分类。返回 (恢复后路径, 错误信息)。"""
        if not self.history:
            return None, "没有可撤销的操作"
        rec = self.history.pop()
        dst = Path(rec["dst"])
        src = Path(rec["src"])
        if not dst.exists():
            return None, f"文件已不存在：{dst.name}"
        try:
            src.parent.mkdir(parents=True, exist_ok=True)
            restored = self._unique(src)
            shutil.move(str(dst), str(restored))
            return str(restored), None
        except OSError as e:
            self.history.append(rec)
            return None, str(e)
