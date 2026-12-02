"""星级评分 + 颜色标签，按绝对路径持久化到 ratings.json。"""
from __future__ import annotations

import json
import threading
from pathlib import Path

# 色标（canonical key）
LABELS = ["red", "orange", "yellow", "green", "blue", "purple"]
LABEL_ZH = {"red": "红", "orange": "橙", "yellow": "黄",
            "green": "绿", "blue": "蓝", "purple": "紫"}
LABEL_EN = {"red": "Red", "orange": "Orange", "yellow": "Yellow",
            "green": "Green", "blue": "Blue", "purple": "Purple"}
LABEL_COLOR = {"red": "#e53935", "orange": "#fb8c00", "yellow": "#fdd835",
               "green": "#43a047", "blue": "#1e88e5", "purple": "#8e24aa"}


class Ratings:
    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data: dict[str, dict] = {}  # abs path -> {"stars": int, "label": str|None}
        self.load()

    def load(self):
        try:
            if self.path.exists():
                self.data = json.loads(self.path.read_text("utf-8"))
        except Exception:
            self.data = {}

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1),
                           "utf-8")
            tmp.replace(self.path)
        except Exception:
            pass

    def get(self, path) -> dict:
        return self.data.get(str(path), {"stars": 0, "label": None})

    def stars(self, path) -> int:
        return int(self.get(path).get("stars") or 0)

    def label(self, path):
        return self.get(path).get("label")

    def set_stars(self, path, stars: int):
        with self._lock:
            rec = self.data.setdefault(str(path), {"stars": 0, "label": None})
            rec["stars"] = max(0, min(5, int(stars)))
            self.save()

    def set_label(self, path, label):
        with self._lock:
            rec = self.data.setdefault(str(path), {"stars": 0, "label": None})
            rec["label"] = label if label in LABELS else None
            self.save()

    def cycle_label(self, path):
        """按顺序循环切换色标（含无）。"""
        cur = self.label(path)
        seq = [None] + LABELS
        idx = seq.index(cur) if cur in seq else 0
        nxt = seq[(idx + 1) % len(seq)]
        self.set_label(path, nxt)
        return nxt

    def rename(self, old, new):
        """文件移动后迁移评分/色标。"""
        with self._lock:
            o, n = str(old), str(new)
            if o in self.data:
                self.data[n] = self.data.pop(o)
                self.save()

    def remove(self, path):
        with self._lock:
            if str(path) in self.data:
                del self.data[str(path)]
                self.save()


_ratings: Ratings | None = None


def get_ratings(path=None) -> Ratings:
    global _ratings
    if _ratings is None:
        from .settings import RATINGS_FILE
        _ratings = Ratings(path or RATINGS_FILE)
    return _ratings
