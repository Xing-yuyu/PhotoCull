"""持久化设置：保存到用户目录（APPDATA/PhotoCull/settings.json）。"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / "PhotoCull"
    d.mkdir(parents=True, exist_ok=True)
    return d


APP_DIR = app_dir()
SETTINGS_FILE = APP_DIR / "settings.json"
RATINGS_FILE = APP_DIR / "ratings.json"
THUMB_DIR = APP_DIR / "thumbcache"
CRASH_LOG = APP_DIR / "crash.log"

DEFAULTS = {
    "language": "zh",            # zh | en
    "preload_ahead": 100,        # 向前预加载数量
    "preload_behind": 30,        # 向后预加载数量（优先向前）
    "prune_cache": True,         # 及时清理预加载范围外的缓存，减少内存占用
    "max_memory": None,          # None = 无限制
    "playback_max": 1920,        # 播放解码宽度上限（低清代理）
    "sort": "name",              # name | date | size | mtime
    "reverse": False,
    "filter": "all",             # all | photo | video | unrated | rated
    "folders": {"waste": "废片", "informal": "非正式", "usable": "可用"},
    "copy_mode": False,          # False=移动 True=复制
    "grid": False,               # 网格线
    "grid_type": "thirds",       # thirds | center | cross
    "histogram": False,          # 直方图窗口
    "clip_warning": False,       # 过曝/欠曝警告
    "loupe": False,              # 局部放大镜
    "loupe_follow": True,        # 放大镜跟随鼠标（否则固定在右上角）
    "burst_gap": 2.0,            # 连拍分组时间间隔（秒）
    "check_updates": True,
    "last_folder": "",
    "last_index": 0,
    "shortcuts": {},             # 快捷键覆盖
    "window": {"w": 1360, "h": 860, "fullscreen": False},
    "splitter": [720, 120],
}


class Settings:
    def __init__(self, path=SETTINGS_FILE):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            if self.path.exists():
                self.data.update(json.loads(self.path.read_text("utf-8")))
        except Exception:
            pass

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2),
                           "utf-8")
            tmp.replace(self.path)
        except Exception:
            pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
