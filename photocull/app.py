"""应用入口。"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from photocull import crashlog
from photocull.settings import CRASH_LOG
from photocull.ui.mainwindow import MainWindow


def parse_size(s):
    """解析内存大小字符串为字节数；'0'/'none'/'unlimited' 返回 None（无限制）。"""
    if s is None:
        return None
    s = str(s).strip().lower()
    if s in ("", "0", "none", "unlimited", "inf", "off", "-1"):
        return None
    m = re.match(r"^([0-9]*\.?[0-9]+)\s*(b|kb|k|mb|m|gb|g|tb|t)?$", s)
    if not m:
        raise argparse.ArgumentTypeError(
            f"无法解析内存大小：{s!r}（示例：2G / 512M / 2000000000）")
    num = float(m.group(1))
    unit = (m.group(2) or "b")
    mult = {"b": 1, "k": 1024, "kb": 1024,
            "m": 1024 ** 2, "mb": 1024 ** 2,
            "g": 1024 ** 3, "gb": 1024 ** 3,
            "t": 1024 ** 4, "tb": 1024 ** 4}[unit]
    return int(num * mult)


def build_parser():
    p = argparse.ArgumentParser(prog="photocull", description="照片视频筛选器 PhotoCull")
    p.add_argument("--max-memory", "-m", type=parse_size, default=None, metavar="SIZE",
                   help="内存缓存上限（如 2G、512M、2000000000）。默认无限制")
    p.add_argument("--preload", "-p", type=int, default=100, metavar="N",
                   help="向前/向后各预加载的文件数量（默认 100，共约 2N 个）")
    p.add_argument("folder", nargs="?", default=None, help="启动时直接打开的素材文件夹")
    return p


def _apply_dark_palette(app: QApplication):
    p = QPalette()
    p.setColor(QPalette.Window, QColor(40, 40, 44))
    p.setColor(QPalette.WindowText, QColor(224, 224, 228))
    p.setColor(QPalette.Base, QColor(28, 28, 32))
    p.setColor(QPalette.AlternateBase, QColor(46, 46, 50))
    p.setColor(QPalette.ToolTipBase, QColor(46, 46, 50))
    p.setColor(QPalette.ToolTipText, QColor(224, 224, 228))
    p.setColor(QPalette.Text, QColor(224, 224, 228))
    p.setColor(QPalette.Button, QColor(48, 48, 52))
    p.setColor(QPalette.ButtonText, QColor(224, 224, 228))
    p.setColor(QPalette.BrightText, QColor(255, 255, 255))
    p.setColor(QPalette.Highlight, QColor(42, 110, 190))
    p.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    app.setPalette(p)


def asset_path(name: str) -> Path:
    """返回资源文件路径（兼容 PyInstaller 冻结后的 _MEIPASS 目录）。"""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base / "photocull" / "assets" / name
    return Path(__file__).resolve().parent / "assets" / name


def main(argv=None):
    args = build_parser().parse_args(argv)
    crashlog.install(CRASH_LOG)
    app = QApplication([sys.argv[0]])
    app.setApplicationName("PhotoCull")
    app.setStyle("Fusion")
    _apply_dark_palette(app)
    icon = asset_path("icon.ico")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "PhotoCull.1")
        except Exception:
            pass
    win = MainWindow(max_memory=args.max_memory, preload=args.preload,
                     folder=args.folder)
    win.show()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(2000, win.check_updates)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
