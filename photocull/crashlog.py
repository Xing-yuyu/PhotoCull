"""崩溃日志：捕获未处理异常写入 APPDATA/PhotoCull/crash.log。"""
from __future__ import annotations

import datetime
import sys
import traceback
from pathlib import Path

LOG_FILE: Path | None = None


def install(log_file: Path):
    global LOG_FILE
    LOG_FILE = Path(log_file)

    def hook(exc_type, exc, tb):
        try:
            if LOG_FILE is not None:
                LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
                with open(LOG_FILE, "a", encoding="utf-8") as f:
                    f.write(f"\n==== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ====\n")
                    f.write("".join(traceback.format_exception(exc_type, exc, tb)))
                    f.write("\n")
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def log(msg: str):
    try:
        if LOG_FILE is not None:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except Exception:
        pass
