"""主窗口：整合查看器、胶片条、分类、评分、对比、时间轴与各类叠加功能。"""
from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QToolBar, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, QSlider,
)

from .. import burst as burstmod
from .. import exporter as exportmod
from .. import formats, histogram as histmod, imageload, i18n, video
from ..cache import ImageCache, Preloader
from ..classify import Classifier
from ..imgutil import np_to_qimage, qimage_to_array
from ..model import FileItem
from ..ratings import LABEL_COLOR, LABEL_EN, LABEL_ZH, get_ratings
from ..settings import get_settings
from .. import updater as updatermod
from ..videoplayer import VideoPlayer
from .viewer import MediaView

SPEEDS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0]

DEFAULT_SHORTCUTS = {
    "open": "Ctrl+O", "prev": "Left", "next": "Right", "play": "Space",
    "undo": "Z", "info": "I", "help": "F1", "delete": "Del",
    "compare": "C", "grid": "G", "histogram": "H", "clip": "B",
    "loupe": "M", "timeline": "T", "adjust": "E", "export": "Ctrl+E",
    "rename": "F2", "fullscreen": "F11", "burst": "K",
}
SHORTCUT_LABELS = {
    "open": "打开文件夹", "prev": "上一个", "next": "下一个", "play": "播放/暂停",
    "undo": "撤销", "info": "照片信息", "help": "帮助", "delete": "删除",
    "compare": "对比模式", "grid": "网格线", "histogram": "直方图", "clip": "过曝警告",
    "loupe": "放大镜", "timeline": "时间轴", "adjust": "临时调色", "export": "导出清单",
    "rename": "批量重命名", "fullscreen": "全屏", "burst": "连拍分组",
}


def _fmt_time(sec: float) -> str:
    sec = max(0, int(round(sec)))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _fmt_time_ff(sec: float, fps: float) -> str:
    """分:秒:帧 格式。"""
    fps = max(1, int(round(fps)))
    total = max(0, int(round(sec * fps)))
    f = total % fps
    s = (total // fps) % 60
    m = total // (fps * 60)
    return f"{m:02d}:{s:02d}:{f:02d}"


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def _fmt_date(epoch: float | None) -> str:
    if not epoch:
        return ""
    import datetime
    return datetime.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")


class ScanWorker(QThread):
    batch = Signal(list)
    finished_scan = Signal()
    error = Signal(str)

    def __init__(self, root, recursive=True):
        super().__init__()
        self.root = root
        self.recursive = recursive

    def run(self):
        try:
            files = formats.scan_folder(self.root, recursive=self.recursive)
            for i in range(0, len(files), 200):
                self.batch.emit(files[i:i + 200])
        except Exception as e:
            self.error.emit(str(e))
        self.finished_scan.emit()


class HistogramWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rgb = None  # (r, g, b) 各 256 计数
        self.setMinimumSize(360, 200)

    def set_data(self, rgb):
        self._rgb = rgb
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(28, 28, 32))
        if self._rgb is None:
            p.setPen(QColor(150, 150, 158))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无数据")
            return
        r, g, b = self._rgb
        w, h = self.width(), self.height()
        mx = max(int(r.max()), int(g.max()), int(b.max()), 1)
        p.setRenderHint(QPainter.Antialiasing, False)
        for arr, color in ((r, QColor(230, 80, 80, 160)),
                           (g, QColor(90, 200, 90, 160)),
                           (b, QColor(90, 130, 240, 160))):
            p.setPen(color)
            pts = []
            for i in range(256):
                x = i * w / 255
                y = h - int(arr[i]) * h / mx
                pts.append((x, y))
            for i in range(1, len(pts)):
                p.drawLine(int(pts[i - 1][0]), int(pts[i - 1][1]),
                           int(pts[i][0]), int(pts[i][1]))
        p.setPen(QColor(120, 120, 130))
        p.drawLine(0, h, w, h)


class ShortcutCaptureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("按下新的快捷键", "Press new shortcut"))
        self.key_seq = None
        self.setFixedSize(340, 150)
        lay = QVBoxLayout(self)
        lab = QLabel(i18n.t("请按下要绑定的按键组合\n（Esc 取消，Backspace 清除）",
                            "Press the key combination\n(Esc cancel, Backspace clear)"))
        lab.setAlignment(Qt.AlignCenter)
        lay.addWidget(lab)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        if e.key() == Qt.Key_Backspace:
            self.key_seq = ""
            self.accept()
            return
        self.key_seq = QKeySequence(e.keyCombination()).toString()
        self.accept()


class ShortcutDialog(QDialog):
    def __init__(self, shortcuts, parent=None):
        super().__init__(parent)
        self.shortcuts = dict(shortcuts)
        self.setWindowTitle(i18n.t("自定义快捷键", "Customize shortcuts"))
        lay = QVBoxLayout(self)
        self.table = QTableWidget(len(SHORTCUT_LABELS), 2)
        self.table.setHorizontalHeaderLabels([i18n.t("功能", "Action"),
                                              i18n.t("快捷键", "Shortcut")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        for row, (key, label) in enumerate(SHORTCUT_LABELS.items()):
            self.table.setItem(row, 0, QTableWidgetItem(label))
            self.table.setItem(row, 1, QTableWidgetItem(self.shortcuts.get(key) or ""))
            self.table.item(row, 0).setData(Qt.UserRole, key)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self._edit)
        self.table.resize(420, 520)
        lay.addWidget(self.table)
        bb = QHBoxLayout()
        ok = QPushButton(i18n.t("保存", "Save"))
        cancel = QPushButton(i18n.t("取消", "Cancel"))
        bb.addStretch(1)
        bb.addWidget(cancel)
        bb.addWidget(ok)
        lay.addLayout(bb)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)

    def _edit(self, row, _col):
        key = self.table.item(row, 0).data(Qt.UserRole)
        dlg = ShortcutCaptureDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.shortcuts[key] = dlg.key_seq or ""
            self.table.item(row, 1).setText(dlg.key_seq or "")

    def result_shortcuts(self):
        return {k: v for k, v in self.shortcuts.items() if v}


class MainWindow(QMainWindow):
    def __init__(self, max_memory=None, preload=None, folder=None):
        super().__init__()
        self.setWindowTitle("照片视频筛选器 PhotoCull")
        self.settings = get_settings()
        i18n.set_lang(self.settings.get("language", "zh"))
        self.ratings = get_ratings()
        imageload.set_wb(self.settings.get("raw_wb", "camera"))

        self.max_memory = max_memory if max_memory is not None else self.settings.get("max_memory")
        self.preload_ahead = self.settings.get("preload_ahead", 100)
        self.preload_behind = self.settings.get("preload_behind", 30)
        if preload is not None:
            self.preload_ahead = int(preload)
            self.preload_behind = max(1, int(preload) // 3)

        self.all_items: list[FileItem] = []
        self.items: list[FileItem] = []
        self.index = -1
        self._by_path: dict[str, int] = {}
        self._cur_meta = None
        self._cur_rotation = 0
        self.image_info: dict[str, dict] = {}
        self.posters: dict[str, object] = {}
        self._undo_stack: list[tuple[int, FileItem]] = []
        self._compare_mode = False
        self._compare_idx = -1
        self._base_arr = None  # 临时调色的基准数组
        self._adjust = {"exposure": 1.0, "brightness": 0.0, "temp": 0.0}
        self._burst_mode = False
        self._burst_groups: list[list[int]] = []
        self._burst_of: dict[int, int] = {}
        self._thumbs_done: set[str] = set()
        _pm = QPixmap(96, 96)
        _pm.fill(QColor(55, 55, 60))
        self._placeholder_icon = QIcon(_pm)

        self.cache = ImageCache(budget_bytes=self.max_memory)
        self.meta_cache: dict[str, dict] = {}
        self.classifier = Classifier(self.settings.get("folders"))
        self.player = VideoPlayer(self)
        self._scan_worker = None
        self._scan_error = None

        self._build_ui()
        self._build_toolbar()
        self.preloader = Preloader(self.cache, self.meta_cache, self)
        self._connect()
        self._apply_settings_to_ui()
        self._set_status(i18n.t("打开文件夹开始筛选（Ctrl+O）", "Open a folder to start (Ctrl+O)"))

        self._mem_timer = QTimer(self)
        self._mem_timer.setInterval(1000)
        self._mem_timer.timeout.connect(self._update_mem_display)
        self._mem_timer.start()

        # 会话记忆
        last = self.settings.get("last_folder")
        if folder:
            self.open_path(folder)
        elif last and os.path.isdir(last):
            self.open_path(last)

    # ---------------- UI ----------------
    def _build_ui(self):
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # 顶部：主查看器 + 对比查看器（水平）
        self.splitter_v = QSplitter(Qt.Horizontal)
        self.splitter_v.setChildrenCollapsible(False)
        self.viewer = MediaView()
        self.viewer2 = MediaView()
        self.viewer2.hide()
        self.splitter_v.addWidget(self.viewer)
        self.splitter_v.addWidget(self.viewer2)
        self.splitter_v.setStretchFactor(0, 1)
        self.splitter_v.setStretchFactor(1, 1)

        # 垂直：查看器 / 进度条 / 胶片条
        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.splitter_v)

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.setFixedHeight(18)
        self.seek_slider.setEnabled(False)
        self._seeking = False
        self.seek_slider.sliderPressed.connect(self._on_seek_pressed)
        self.seek_slider.sliderMoved.connect(self._on_seek_moved)
        self.seek_slider.sliderReleased.connect(self._on_seek_released)
        self.splitter.addWidget(self.seek_slider)

        self.filmstrip = QListWidget()
        self.filmstrip.setViewMode(QListWidget.IconMode)
        self.filmstrip.setFlow(QListWidget.LeftToRight)
        self.filmstrip.setWrapping(False)
        self.filmstrip.setResizeMode(QListWidget.Adjust)
        self.filmstrip.setMovement(QListWidget.Static)
        self.filmstrip.setIconSize(QSize(96, 96))
        self.filmstrip.setMinimumHeight(60)
        self.filmstrip.setFocusPolicy(Qt.NoFocus)
        self.filmstrip.setSelectionMode(QListWidget.SingleSelection)
        self.filmstrip.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.splitter.addWidget(self.filmstrip)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes(self.settings.get("splitter", [720, 120]))

        lay.addWidget(self.splitter)
        self.setCentralWidget(central)

        # 直方图浮窗
        self.hist_dlg = QDialog(self)
        self.hist_dlg.setWindowTitle(i18n.t("直方图", "Histogram"))
        hl = QVBoxLayout(self.hist_dlg)
        self.hist_widget = HistogramWidget()
        hl.addWidget(self.hist_widget)
        self.hist_dlg.resize(400, 260)

    def _build_toolbar(self):
        tb = QToolBar(i18n.t("主工具栏", "Main"))
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        self._tb = tb

        self._act_open = tb.addAction("打开文件夹")
        tb.addSeparator()
        self._act_prev = tb.addAction("◀")
        self._act_next = tb.addAction("▶")
        self._act_play = tb.addAction("▶ 播放")
        self._act_slower = tb.addAction("减速")
        self._speed_label = QLabel("1.0x")
        self._speed_label.setMinimumWidth(40)
        tb.addWidget(self._speed_label)
        self._act_faster = tb.addAction("加速")
        tb.addSeparator()
        self._act_compare = tb.addAction("对比 C")
        self._act_grid = tb.addAction("网格 G")
        self._act_hist = tb.addAction("直方图 H")
        self._act_clip = tb.addAction("过曝 B")
        self._act_loupe = tb.addAction("放大镜 M")
        tb.addSeparator()
        self._act_zoomout = tb.addAction("缩小 -")
        self._act_fit = tb.addAction("适应 0")
        self._act_zoomin = tb.addAction("放大 +")
        self._act_rot = tb.addAction("旋转 R")
        tb.addSeparator()

        # 分类按钮（动态，最多 9 个）
        self._class_actions = []
        for i in range(1, 10):
            name = self.classifier.folder_name(str(i))
            act = tb.addAction(f"{name} [{i}]")
            act.setVisible(bool(name.strip()))
            self._class_actions.append(act)
        tb.addSeparator()
        self._act_undo = tb.addAction("撤销 Z")
        self._act_delete = tb.addAction("删除 Del")
        self._act_export = tb.addAction("导出")
        self._act_rename = tb.addAction("重命名")
        tb.addSeparator()
        self._act_sort = QComboBox()
        self._act_sort.addItems([i18n.t("按文件名", "By name"), i18n.t("按拍摄时间", "By date"),
                                 i18n.t("按大小", "By size"), i18n.t("按修改时间", "By mtime")])
        self._act_sort.setMinimumWidth(90)
        tb.addWidget(self._act_sort)
        self._act_filter = QComboBox()
        self._act_filter.addItems([i18n.t("全部", "All"), i18n.t("照片", "Photos"),
                                   i18n.t("视频", "Videos"), i18n.t("未评级", "Unrated"),
                                   i18n.t("已评级", "Rated")])
        self._act_filter.setMinimumWidth(80)
        tb.addWidget(self._act_filter)
        tb.addSeparator()
        self._act_settings = tb.addAction(i18n.t("设置", "Settings"))
        self._act_help = tb.addAction(i18n.t("帮助 F1", "Help F1"))

        self._status_main = QLabel("")
        self._status_main.setMinimumWidth(360)
        self._rating_label = QLabel("")
        self._mem_label = QLabel("")
        self._status_time = QLabel("")
        self.statusBar().addWidget(self._status_main, 1)
        self.statusBar().addWidget(self._rating_label)
        self.statusBar().addPermanentWidget(self._mem_label)
        self.statusBar().addPermanentWidget(self._status_time)
        self._retranslate()

    def _retranslate(self):
        t = i18n.t
        self.setWindowTitle(t("照片视频筛选器 PhotoCull", "PhotoCull"))
        self._act_open.setText(t("打开文件夹", "Open Folder"))
        self._act_play.setText(t("▶ 播放", "▶ Play"))
        self._act_slower.setText(t("减速", "Slower"))
        self._act_faster.setText(t("加速", "Faster"))
        self._act_compare.setText(t("对比 C", "Compare C"))
        self._act_grid.setText(t("网格 G", "Grid G"))
        self._act_hist.setText(t("直方图 H", "Histogram H"))
        self._act_clip.setText(t("过曝 B", "Clip B"))
        self._act_loupe.setText(t("放大镜 M", "Loupe M"))
        self._act_zoomout.setText(t("缩小 -", "Zoom -"))
        self._act_fit.setText(t("适应 0", "Fit 0"))
        self._act_zoomin.setText(t("放大 +", "Zoom +"))
        self._act_rot.setText(t("旋转 R", "Rotate R"))
        self._act_undo.setText(t("撤销 Z", "Undo Z"))
        self._act_delete.setText(t("删除 Del", "Delete Del"))
        self._act_export.setText(t("导出", "Export"))
        self._act_rename.setText(t("重命名", "Rename"))
        self._act_settings.setText(t("设置", "Settings"))
        self._act_help.setText(t("帮助 F1", "Help F1"))
        for i, act in enumerate(self._class_actions, start=1):
            nm = self.classifier.folder_name(str(i))
            act.setText(f"{nm} [{i}]" if nm.strip() else "")
            act.setVisible(bool(nm.strip()))
        si = self._act_sort.currentIndex()
        self._act_sort.blockSignals(True)
        self._act_sort.clear()
        self._act_sort.addItems([t("按文件名", "By name"), t("按拍摄时间", "By date"),
                                 t("按大小", "By size"), t("按修改时间", "By mtime")])
        self._act_sort.setCurrentIndex(si)
        self._act_sort.blockSignals(False)
        fi = self._act_filter.currentIndex()
        self._act_filter.blockSignals(True)
        self._act_filter.clear()
        self._act_filter.addItems([t("全部", "All"), t("照片", "Photos"), t("视频", "Videos"),
                                   t("未评级", "Unrated"), t("已评级", "Rated")])
        self._act_filter.setCurrentIndex(fi)
        self._act_filter.blockSignals(False)

    def _apply_settings_to_ui(self):
        s = self.settings
        sort_map = {"name": 0, "date": 1, "size": 2, "mtime": 3}
        self._act_sort.setCurrentIndex(sort_map.get(s.get("sort", "name"), 0))
        filter_map = {"all": 0, "photo": 1, "video": 2, "unrated": 3, "rated": 4}
        self._act_filter.setCurrentIndex(filter_map.get(s.get("filter", "all"), 0))
        self.viewer.set_grid(s.get("grid", False), s.get("grid_type", "thirds"))
        self.viewer.set_loupe(s.get("loupe", False))
        self.viewer.set_loupe_follow(s.get("loupe_follow", True))
        # 直方图窗口不在启动时自动打开，避免每次启动都弹窗
        if s.get("clip_warning", False):
            self.viewer.set_clip_overlay(self._build_clip_overlay(self.viewer.image()))
        w = s.get("window", {})
        self.resize(w.get("w", 1360), w.get("h", 860))
        if w.get("fullscreen"):
            self.showFullScreen()

    def _connect(self):
        t = self._tb
        self._act_open.triggered.connect(self.open_folder)
        self._act_prev.triggered.connect(self.prev_file)
        self._act_next.triggered.connect(self.next_file)
        self._act_play.triggered.connect(self._toggle_play)
        self._act_slower.triggered.connect(lambda: self._change_speed(-1))
        self._act_faster.triggered.connect(lambda: self._change_speed(1))
        self._act_compare.triggered.connect(self.toggle_compare)
        self._act_grid.triggered.connect(self.toggle_grid)
        self._act_hist.triggered.connect(self.toggle_histogram)
        self._act_clip.triggered.connect(self.toggle_clip)
        self._act_loupe.triggered.connect(self.toggle_loupe)
        self._act_zoomout.triggered.connect(self.viewer.zoom_out)
        self._act_zoomin.triggered.connect(self.viewer.zoom_in)
        self._act_fit.triggered.connect(self.viewer.set_fit)
        self._act_rot.triggered.connect(lambda: self.viewer.rotate(90))
        for i, act in enumerate(self._class_actions, start=1):
            act.triggered.connect(lambda _=False, k=i: self.classify(k))
        self._act_undo.triggered.connect(self.undo)
        self._act_delete.triggered.connect(self.delete_current)
        self._act_export.triggered.connect(self.export_list)
        self._act_rename.triggered.connect(self.batch_rename)
        self._act_sort.currentIndexChanged.connect(self._on_sort_changed)
        self._act_filter.currentIndexChanged.connect(self._on_filter_changed)
        self._act_settings.triggered.connect(self.show_settings)
        self._act_help.triggered.connect(self.show_help)
        self.filmstrip.itemClicked.connect(self._on_strip_clicked)

        self.player.frameReady.connect(self._on_frame)
        self.player.positionChanged.connect(self._on_position)
        self.player.stateChanged.connect(self._on_play_state)
        self.player.ended.connect(lambda: self._set_status("视频播放结束"))
        self.player.errorOccurred.connect(lambda e: self._set_status("视频错误：" + e))

        self.preloader.imageReady.connect(self._on_image_ready)
        self.preloader.thumbReady.connect(self._on_thumb_ready)
        self.preloader.posterReady.connect(self._on_poster_ready)
        self.preloader.failed.connect(self._on_load_failed)

    # ---------------- 打开 / 扫描 ----------------
    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, i18n.t("选择素材文件夹", "Choose folder"))
        if not d:
            return
        self.open_path(d)

    def open_path(self, path: str):
        # 规范化路径：UNC/正反斜杠/尾部斜杠统一，避免网络共享路径识别失败
        try:
            path = str(Path(path))
        except Exception:
            pass
        self._set_status(i18n.t("正在扫描…", "Scanning…"))
        if self._scan_worker is not None:
            self._scan_worker.terminate()
        self._scan_error = None
        self._scan_worker = ScanWorker(path, recursive=True)
        self._scan_worker.batch.connect(self._on_scan_batch)
        self._scan_worker.finished_scan.connect(self._on_scan_done)
        self._scan_worker.error.connect(self._on_scan_error)
        self._reset_state()
        self._scan_worker.start()

    def _on_scan_error(self, msg: str):
        self._scan_error = msg

    def _reset_state(self):
        self.player.stop()
        self.viewer.clear()
        self.viewer2.clear()
        self.cache.clear()
        self.meta_cache.clear()
        self.posters.clear()
        self.image_info.clear()
        self.classifier.history.clear()
        self._undo_stack.clear()
        self.all_items = []
        self.items = []
        self._by_path = {}
        self.index = -1
        self._cur_meta = None
        self.filmstrip.clear()

    def _on_scan_batch(self, paths):
        for p in paths:
            self.all_items.append(FileItem(str(p)))
        self._rebuild_view(keep_index=True)

    def _on_scan_done(self):
        if not self.all_items:
            if self._scan_error:
                QMessageBox.warning(self, i18n.t("提示", "Info"),
                                    i18n.t("无法访问该文件夹", "Cannot access folder")
                                    + "：\n" + self._scan_error)
                self._set_status(i18n.t("扫描失败", "Scan failed"))
            else:
                QMessageBox.information(self, i18n.t("提示", "Info"),
                                        i18n.t("该文件夹下没有可预览的图片或视频", "No media found"))
                self._set_status(i18n.t("无文件", "No files"))
            return
        self.settings.set("last_folder", self._current_folder())
        self.settings.save()

    def _current_folder(self) -> str:
        if self.items:
            return str(Path(self.items[0].dir)) if self.items else ""
        return ""

    # ---------------- 排序 / 过滤 ----------------
    def _sort_key(self, it: FileItem):
        mode = self.settings.get("sort", "name")
        if mode == "date":
            d = it.date if it.date is not None else self._ensure_date(it)
            return (d if d is not None else 0)
        if mode == "size":
            return it.size
        if mode == "mtime":
            try:
                return os.path.getmtime(it.path)
            except OSError:
                return 0
        return formats.natural_key(it.name)

    def _ensure_date(self, it: FileItem) -> float | None:
        if it.date is not None:
            return it.date
        d = imageload.read_date(it.path)
        if d is None:
            try:
                d = os.path.getmtime(it.path)
            except OSError:
                d = None
        it.date = d
        return d

    def _matches_filter(self, it: FileItem) -> bool:
        f = self.settings.get("filter", "all")
        if f == "photo":
            return not it.is_video
        if f == "video":
            return it.is_video
        if f == "unrated":
            return self.ratings.stars(it.path) == 0 and self.ratings.label(it.path) is None
        if f == "rated":
            return self.ratings.stars(it.path) > 0 or self.ratings.label(it.path) is not None
        return True

    def _rebuild_view(self, keep_index=True):
        cur = self.items[self.index].path if (0 <= self.index < len(self.items)) else None
        self.all_items.sort(key=self._sort_key, reverse=self.settings.get("reverse", False))
        self.items = [it for it in self.all_items if self._matches_filter(it)]
        self._by_path = {str(it.path): i for i, it in enumerate(self.items)}
        self.filmstrip.clear()
        self._thumbs_done = set()
        for it in self.items:
            item = QListWidgetItem(self._strip_text(it))
            self._style_strip_item(item, it)
            item.setIcon(self._placeholder_icon)  # 占位图标，保证可点击
            self.filmstrip.addItem(item)
        if not self.items:
            self.index = -1
            self.viewer.clear()
            return
        if keep_index and cur:
            self.index = self._by_path.get(cur, 0)
        else:
            self.index = 0
        self.go_to(self.index)

    def _strip_text(self, it: FileItem) -> str:
        stars = "★" * self.ratings.stars(it.path)
        return (stars + " " + it.name) if stars else it.name

    def _style_strip_item(self, item, it: FileItem):
        lbl = self.ratings.label(it.path)
        if lbl and lbl in LABEL_COLOR:
            item.setForeground(QColor(LABEL_COLOR[lbl]))
        elif self.ratings.stars(it.path) > 0:
            item.setForeground(QColor(255, 200, 60))

    def _on_sort_changed(self, idx):
        m = {0: "name", 1: "date", 2: "size", 3: "mtime"}[idx]
        self.settings.set("sort", m)
        self.settings.save()
        self._rebuild_view()

    def _on_filter_changed(self, idx):
        m = {0: "all", 1: "photo", 2: "video", 3: "unrated", 4: "rated"}[idx]
        self.settings.set("filter", m)
        self.settings.save()
        self._rebuild_view(keep_index=False)

    # ---------------- 导航 ----------------
    def go_to(self, i: int):
        n = len(self.items)
        if n == 0:
            self.index = -1
            self.viewer.clear()
            return
        i = max(0, min(i, n - 1))
        self.index = i
        self.player.stop()
        self._act_play.setText(i18n.t("▶ 播放", "▶ Play"))
        self._speed_label.setText("1.0x")
        self.viewer.clear()
        self.viewer2.clear()
        self._cur_meta = None
        self._base_arr = None
        self._adjust = {"exposure": 1.0, "brightness": 0.0, "temp": 0.0}
        item = self.items[i]
        self._select_strip(i)
        self._update_wanted()
        self._update_rating_label()
        if item.is_video:
            self._show_video(item)
        else:
            self._show_image(item)
        self._preload_neighbors()
        if self._compare_mode:
            self._refresh_compare()

    def prev_file(self):
        if self._burst_mode:
            self._burst_nav(-1)
        else:
            self.go_to(self.index - 1)

    def next_file(self):
        if self._burst_mode:
            self._burst_nav(1)
        else:
            self.go_to(self.index + 1)

    def _is_video(self) -> bool:
        return self.index >= 0 and self.items[self.index].is_video

    def _select_strip(self, i: int):
        self.filmstrip.setCurrentRow(i)
        item = self.filmstrip.item(i)
        if item is not None:
            self.filmstrip.scrollToItem(item, QAbstractItemView.PositionAtCenter)

    def _on_strip_clicked(self, item):
        row = self.filmstrip.row(item)
        if row != self.index:
            self.go_to(row)

    # ---------------- 显示 ----------------
    def _base_status(self) -> str:
        if self.index < 0 or self.index >= len(self.items):
            return ""
        return f"{self.index + 1}/{len(self.items)}  ·  {self.items[self.index].label()}"

    def _set_status(self, text: str):
        self._status_main.setText(text)

    def _show_image(self, item: FileItem):
        self.seek_slider.setEnabled(False)
        self.seek_slider.setVisible(False)
        self.seek_slider.setValue(0)
        img = self.cache.get(item.path)
        if img is not None:
            self._display_image(img, item)
        else:
            self.viewer.show_loading(i18n.t("解码中…", "Decoding…"))
            self._set_status(f"{self._base_status()}  ·  {i18n.t('解码中…', 'Decoding…')}")
            self.preloader.submit_image(0, item.path)

    def _display_image(self, img, item, info=None):
        self._base_arr = qimage_to_array(img)
        self._apply_adjust_and_display(img)
        desc = self._describe_image(info, img)
        self._set_status(f"{self._base_status()}  ·  {desc}")
        self._update_histogram(img)

    def _show_video(self, item: FileItem):
        meta = self.meta_cache.get(item.path)
        try:
            if meta is None:
                meta = video.probe_video(item.path)
                self.meta_cache[item.path] = meta
        except Exception as e:
            self.viewer.show_loading("视频读取失败")
            self._set_status(f"{self._base_status()}  ·  视频读取失败：{e}")
            return
        self._cur_meta = meta
        self._cur_rotation = meta.get("rotation", 0)
        self.seek_slider.setEnabled(True)
        self.seek_slider.setVisible(True)
        self.seek_slider.setRange(0, max(1, int((meta.get("duration") or 0) * 1000)))
        self.seek_slider.setValue(0)
        poster = self.posters.get(item.path)
        self.player.load(meta, poster)
        self._speed_label.setText("1.0x")
        if poster is not None:
            self.viewer.set_image(poster, self._cur_rotation)
            self._set_status(f"{self._base_status()}  ·  {self._describe_video(meta)}")
        else:
            self.viewer.show_loading(i18n.t("加载视频首帧…", "Loading first frame…"))
            self._set_status(f"{self._base_status()}  ·  {self._describe_video(meta)}")
            self.preloader.submit_poster(0, item.path)

    @staticmethod
    def _describe_image(info, img) -> str:
        if info and info.get("width"):
            return f"{info['width']}×{info['height']} · {info.get('color', 'sRGB')}"
        if img is not None:
            return f"{img.width()}×{img.height()} · sRGB"
        return ""

    @staticmethod
    def _describe_video(meta) -> str:
        d = f"{meta['width']}×{meta['height']} · {meta['fps']:.2f}fps"
        if meta.get("is_hdr"):
            d += " · HDR→SDR"
        else:
            cs = meta.get("color_space") or ("bt709" if meta["height"] >= 720 else "bt601")
            d += f" · {cs}"
        if meta.get("rotation"):
            d += f" · 旋转{meta['rotation']}°"
        return d

    # ---------------- 预加载 ----------------
    def _update_wanted(self):
        paths = set()
        lo = max(0, self.index - self.preload_behind)
        hi = min(len(self.items), self.index + self.preload_ahead + 1)
        for j in range(lo, hi):
            paths.add(str(self.items[j].path))
        self.preloader.set_wanted(paths)
        if self.settings.get("prune_cache", True):
            # 及时清理预加载范围外的缓存，减少内存占用
            self.cache.prune(paths)
            for p in list(self.posters.keys()):
                if p not in paths:
                    self.posters.pop(p, None)

    def _preload_neighbors(self):
        self._update_wanted()
        n = len(self.items)
        lo = max(0, self.index - self.preload_behind)
        hi = min(n, self.index + self.preload_ahead + 1)
        for j in range(lo, hi):
            d = abs(j - self.index)
            if d == 0:
                continue
            item = self.items[j]
            if item.is_video:
                if item.path not in self.posters:
                    self.preloader.submit_poster(d, item.path)
            else:
                if not self.cache.contains(item.path):
                    self.preloader.submit_image(d, item.path)
        tlo = max(0, self.index - 30)
        thi = min(n, self.index + 31)
        for j in range(tlo, thi):
            if self.items[j].path not in self._thumbs_done:
                self.preloader.submit_thumb(10 + abs(j - self.index), self.items[j].path)

    # ---------------- 信号处理 ----------------
    def _on_frame(self, img):
        if self._is_video():
            self._base_arr = qimage_to_array(img)
            self._apply_adjust_and_display(img, is_frame=True)
            self._update_histogram(img)

    def _apply_adjust_and_display(self, img, is_frame=False):
        adj = self._adjust
        if (adj["exposure"] == 1.0 and adj["brightness"] == 0.0 and adj["temp"] == 0.0) or self._base_arr is None:
            if is_frame:
                self.viewer.set_frame(img, self._cur_rotation)
            else:
                self.viewer.set_image(img, self._cur_rotation if is_frame else 0)
            return
        import numpy as np
        arr = self._base_arr.astype(np.float32) * adj["exposure"] + adj["brightness"] * 255.0
        arr[:, :, 0] += adj["temp"] * 40.0
        arr[:, :, 2] -= adj["temp"] * 40.0
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        if is_frame:
            self.viewer.set_frame(np_to_qimage(arr), self._cur_rotation)
        else:
            self.viewer.set_image(np_to_qimage(arr), 0)

    def _on_position(self, sec: float):
        dur = self._cur_meta.get("duration", 0) if self._cur_meta else 0
        fps = self._cur_meta.get("fps", 30) if self._cur_meta else 30
        self._status_time.setText(
            f"{_fmt_time_ff(sec, fps)} / {_fmt_time_ff(dur, fps)}   {self.player.speed():.2f}x")
        if not self._seeking:
            self.seek_slider.setValue(int(sec * 1000))

    def _on_seek_pressed(self):
        self._seeking = True
        self._seek_was_playing = self.player.is_playing()

    def _on_seek_moved(self, val):
        if self._cur_meta:
            fps = self._cur_meta.get("fps", 30)
            self._status_time.setText(
                f"{_fmt_time_ff(val / 1000.0, fps)} / {_fmt_time_ff(self._cur_meta.get('duration', 0), fps)}")

    def _on_seek_released(self):
        t = self.seek_slider.value() / 1000.0
        self._seeking = False
        if self._is_video():
            self.player.seek(t, keep_playing=getattr(self, "_seek_was_playing", False))

    def _on_play_state(self, playing: bool):
        self._act_play.setText(i18n.t("⏸ 暂停", "⏸ Pause") if playing else i18n.t("▶ 播放", "▶ Play"))

    def _on_image_ready(self, path, img, info):
        if info.get("preview"):
            # RAW 快速预览：立即显示，等完整解码再替换
            if self.index >= 0 and self.items[self.index].path == path:
                self.viewer.set_image(img, 0)
                self._set_status(f"{self._base_status()}  ·  {i18n.t('完整解码中…', 'Full decode…')}")
            return
        self.image_info[path] = info
        self._set_strip_icon(path, img)
        if self.index >= 0 and self.items[self.index].path == path:
            self._display_image(img, self.items[self.index], info)

    def _on_thumb_ready(self, path, img):
        self._set_strip_icon(path, img)

    def _on_poster_ready(self, path, img):
        self.posters[path] = img
        self._set_strip_icon(path, img)
        if self.index >= 0 and self.items[self.index].path == path:
            self.viewer.set_image(img, self._cur_rotation)
            if self._cur_meta:
                self._set_status(f"{self._base_status()}  ·  {self._describe_video(self._cur_meta)}")

    def _on_load_failed(self, path, err):
        if self.index >= 0 and self.items[self.index].path == path:
            self.viewer.show_loading(i18n.t("加载失败", "Load failed"))
            self._set_status(f"{self._base_status()}  ·  加载失败：{err}")

    def _set_strip_icon(self, path, img):
        idx = self._by_path.get(path)
        if idx is None or not (0 <= idx < self.filmstrip.count()):
            return
        it = self.filmstrip.item(idx)
        if it is None:
            return
        pm = QPixmap.fromImage(img)
        if pm.width() > 96 or pm.height() > 96:
            pm = pm.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        it.setIcon(QIcon(pm))
        self._thumbs_done.add(path)

    # ---------------- 分类 / 撤销 / 删除 ----------------
    def classify(self, key: int):
        if self.index < 0 or self.index >= len(self.items):
            return
        if str(key) not in self.classifier.folders:
            return  # 未定义的分类文件夹，忽略该键
        item = self.items[self.index]
        self.player.stop()
        # 记录下一个/上一个文件路径，用于分类后跳转（删除当前项后定位到下一张）
        nxt = self.items[self.index + 1].path if self.index + 1 < len(self.items) else None
        prv = self.items[self.index - 1].path if self.index > 0 else None
        newpath = None
        err = None
        tries = 12 if item.is_video else 1
        copy_mode = self.settings.get("copy_mode", False)
        for _ in range(tries):
            newpath, err = self.classifier.move_to(item.path, key, copy_mode=copy_mode)
            if err is None:
                break
            time.sleep(0.1)
        if err:
            self._set_status(f"移动失败：{err}")
            return
        if newpath is None:
            self._set_status(f"{item.name} 已在目标文件夹")
            return
        self._undo_stack.append((self.index, item))
        if newpath and newpath != item.path:
            self.ratings.rename(item.path, newpath)
        if not copy_mode:
            self.cache.remove(item.path)
            self.meta_cache.pop(item.path, None)
            self.posters.pop(item.path, None)
            self.image_info.pop(item.path, None)
            self.ratings.remove(item.path)
            self.all_items.remove(item)
        else:
            # 复制模式：原文件保留，仅从列表移除（可撤销恢复条目）
            self.all_items.remove(item)
        self._rebuild_view(keep_index=False)
        folder = self.classifier.folder_name(key)
        self._set_status(f"{item.name}  →  {folder}/")
        if not self.items:
            self.index = -1
            self._show_done()
            self._status_time.setText("")
            return
        # 定位到下一张（删除的是最后一张则上一张）
        if nxt and nxt in self._by_path:
            self.index = self._by_path[nxt]
        elif prv and prv in self._by_path:
            self.index = self._by_path[prv]
        else:
            self.index = 0
        self.go_to(self.index)

    def undo(self):
        if not self._undo_stack:
            self._set_status(i18n.t("没有可撤销的操作", "Nothing to undo"))
            return
        restored, err = self.classifier.undo_last()
        if err:
            self._set_status(f"撤销失败：{err}")
            return
        idx, item = self._undo_stack.pop()
        if restored and restored != item.path:
            self.ratings.rename(item.path, restored)
            item.path = restored
        if item not in self.all_items:
            self.all_items.append(item)
        self._rebuild_view(keep_index=False)
        pos = self._by_path.get(item.path, 0)
        self.go_to(pos)
        self._set_status(f"已撤销：{item.name}")

    def delete_current(self):
        if self.index < 0 or self.index >= len(self.items):
            return
        item = self.items[self.index]
        self.player.stop()
        r = QMessageBox.question(
            self, i18n.t("删除确认", "Delete"),
            i18n.t("把 {0} 移入回收站？", "Move {0} to Recycle Bin?").format(item.name),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            from send2trash import send2trash
            send2trash(item.path)
        except Exception as e:
            self._set_status(f"删除失败：{e}")
            return
        self.cache.remove(item.path)
        self.meta_cache.pop(item.path, None)
        self.posters.pop(item.path, None)
        self.image_info.pop(item.path, None)
        self.ratings.remove(item.path)
        self.all_items.remove(item)
        self._rebuild_view()
        if not self.items:
            self._show_done()
            return
        if self.index >= len(self.items):
            self.index = len(self.items) - 1
        self.go_to(self.index)

    def _show_done(self):
        self.viewer.show_loading(i18n.t("筛完啦~休息一下吧~\n\n（Ctrl+O 打开新的文件夹继续）",
                                        "All done! Take a break~\n\n(Ctrl+O to open a new folder)"))
        self._set_status(i18n.t("全部筛选完成，休息一下吧~", "All done, take a break~"))

    # ---------------- 连拍分组 ----------------
    def toggle_burst(self):
        self._burst_mode = not self._burst_mode
        if self._burst_mode:
            self._compute_bursts()
            n = sum(len(g) for g in self._burst_groups)
            self._set_status(i18n.t(f"连拍分组：开（{n} 组，←/→ 组内切换）",
                                    f"Burst grouping: on ({n} groups)"))
        else:
            self._set_status(i18n.t("连拍分组：关", "Burst grouping: off"))

    def _compute_bursts(self):
        gap = self.settings.get("burst_gap", 2.0)
        photos = []
        for i, it in enumerate(self.items):
            if it.is_video:
                continue
            d = it.date if it.date is not None else self._ensure_date(it)
            if d is not None:
                photos.append((i, d))
        photos.sort(key=lambda x: x[1])
        groups = []
        cur = []
        last = None
        for i, d in photos:
            if last is not None and (d - last) >= gap:
                if len(cur) > 1:
                    groups.append(cur)
                cur = []
            cur.append(i)
            last = d
        if len(cur) > 1:
            groups.append(cur)
        self._burst_groups = groups
        self._burst_of = {}
        for gid, g in enumerate(groups):
            for i in g:
                self._burst_of[i] = gid

    def _burst_nav(self, delta: int):
        i = self.index
        gid = self._burst_of.get(i)
        if gid is None:
            self.go_to(i + delta)
            return
        g = self._burst_groups[gid]
        pos = g.index(i)
        npos = pos + delta
        if 0 <= npos < len(g):
            self.go_to(g[npos])
        else:
            ng = gid + delta
            if 0 <= ng < len(self._burst_groups):
                target = self._burst_groups[ng][0] if delta > 0 else self._burst_groups[ng][-1]
                self.go_to(target)
            else:
                self.go_to(i + delta)

    # ---------------- 评分 / 色标 ----------------
    def set_stars(self, n: int):
        if self.index < 0:
            return
        item = self.items[self.index]
        self.ratings.set_stars(item.path, n)
        self._refresh_strip_item(self.index)
        self._update_rating_label()

    def cycle_label(self):
        if self.index < 0:
            return
        item = self.items[self.index]
        lbl = self.ratings.cycle_label(item.path)
        self._refresh_strip_item(self.index)
        self._update_rating_label()

    def _refresh_strip_item(self, idx):
        if 0 <= idx < self.filmstrip.count():
            it = self.filmstrip.item(idx)
            if it is not None:
                item = self.items[idx]
                it.setText(self._strip_text(item))
                self._style_strip_item(it, item)

    def _update_rating_label(self):
        if self.index < 0:
            self._rating_label.setText("")
            return
        item = self.items[self.index]
        stars = self.ratings.stars(item.path)
        lbl = self.ratings.label(item.path)
        txt = "★" * stars if stars else ""
        if lbl:
            nm = LABEL_ZH.get(lbl, lbl) if i18n.lang() == "zh" else LABEL_EN.get(lbl, lbl)
            txt = (txt + " " + nm).strip()
        self._rating_label.setText(txt)

    def cycle_raw_wb(self):
        """循环切换 RAW 白平衡：相机 → 自动 → 日光。"""
        if self.index < 0 or self.items[self.index].is_video:
            return
        item = self.items[self.index]
        if not item.is_raw:
            return
        modes = ["camera", "auto", "daylight"]
        cur = imageload.get_wb()
        nxt = modes[(modes.index(cur) + 1) % len(modes)]
        imageload.set_wb(nxt)
        self.settings.set("raw_wb", nxt)
        self.settings.save()
        self.cache.remove(item.path)
        self.preloader.submit_image(0, item.path)
        labels = {"camera": i18n.t("相机白平衡", "Camera WB"),
                  "auto": i18n.t("自动白平衡", "Auto WB"),
                  "daylight": i18n.t("日光白平衡", "Daylight WB")}
        self._set_status(f"{item.name} · {labels[nxt]}")

    # ---------------- 对比模式 ----------------
    def toggle_compare(self):
        self._compare_mode = not self._compare_mode
        self.viewer2.setVisible(self._compare_mode)
        self.settings.set("compare_mode", self._compare_mode)
        self.settings.save()
        if self._compare_mode:
            self._refresh_compare()
        self._set_status(i18n.t("对比模式：开", "Compare: on") if self._compare_mode
                         else i18n.t("对比模式：关", "Compare: off"))

    def _refresh_compare(self):
        j = self.index + 1
        if j >= len(self.items):
            j = max(0, self.index - 1)
        if j == self.index or j < 0:
            self.viewer2.clear()
            return
        self._compare_idx = j
        item = self.items[j]
        img = self.cache.get(item.path)
        if img is not None:
            self.viewer2.set_image(img, 0)
        else:
            self.viewer2.show_loading("…")
            self.preloader.submit_image(1, item.path)

    # ---------------- 叠加 / 窗口 ----------------
    def toggle_grid(self):
        v = not self.settings.get("grid", False)
        self.settings.set("grid", v)
        self.settings.save()
        self.viewer.set_grid(v, self.settings.get("grid_type", "thirds"))
        self._set_status(i18n.t("网格线：开", "Grid: on") if v else i18n.t("网格线：关", "Grid: off"))

    def toggle_histogram(self):
        v = not self.hist_dlg.isVisible()
        self.hist_dlg.setVisible(v)
        self.settings.set("histogram", v)
        self.settings.save()
        if v:
            self._update_histogram(self.viewer.image())
            self.hist_dlg.adjustSize()
            x = self.x() + self.width() - self.hist_dlg.width() - 24
            y = self.y() + self.height() - self.hist_dlg.height() - 24
            self.hist_dlg.move(max(0, x), max(0, y))

    def toggle_clip(self):
        v = not self.settings.get("clip_warning", False)
        self.settings.set("clip_warning", v)
        self.settings.save()
        self.viewer.set_clip_overlay(self._build_clip_overlay(self.viewer.image()) if v else None)
        self._set_status(i18n.t("过曝警告：开", "Clip warning: on") if v else i18n.t("过曝警告：关", "Clip warning: off"))

    def toggle_loupe(self):
        v = not self.settings.get("loupe", False)
        self.settings.set("loupe", v)
        self.settings.save()
        self.viewer.set_loupe(v)
        self._set_status(i18n.t("放大镜：开", "Loupe: on") if v else i18n.t("放大镜：关", "Loupe: off"))

    def _build_clip_overlay(self, img):
        if img is None or img.isNull():
            return None
        arr = qimage_to_array(img)
        shadow, high = histmod.clip_mask(arr)
        if shadow is None:
            return None
        import numpy as np
        overlay = np.zeros((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
        overlay[shadow, 2] = 255  # 蓝色 = 死黑
        overlay[shadow, 3] = 160
        overlay[high, 0] = 255   # 红色 = 死白
        overlay[high, 3] = 160
        from PySide6.QtGui import QImage as _QI
        h, w = overlay.shape[:2]
        q = _QI(overlay.tobytes(), w, h, w * 4, _QI.Format_RGBA8888)
        return q.copy()

    def _update_histogram(self, img):
        if not self.hist_dlg.isVisible() or img is None or img.isNull():
            return
        small = img
        if img.width() > 1024:
            small = img.scaledToWidth(1024, Qt.SmoothTransformation)
        arr = qimage_to_array(small)
        self.hist_widget.set_data(histmod.rgb_histogram(arr))

    def _update_mem_display(self):
        used = self.cache.used_bytes
        txt = i18n.t("缓存", "cache")
        if self.max_memory:
            txt += f" {used / 1048576:.0f}/{self.max_memory / 1048576:.0f} MB"
        else:
            txt += f" {used / 1048576:.0f} MB"
        txt += f" · {self.cache.count}"
        self._mem_label.setText(txt)

    # ---------------- 播放控制 ----------------
    def _toggle_play(self):
        if self._is_video():
            self.player.toggle()

    def _on_space(self):
        if self.index < 0:
            return
        if self.items[self.index].is_video:
            self.player.toggle()
        else:
            self.next_file()

    def _change_speed(self, d: int):
        if not self._is_video():
            return
        cur = self.player.speed()
        idx = min(range(len(SPEEDS)), key=lambda i: abs(SPEEDS[i] - cur))
        idx = max(0, min(len(SPEEDS) - 1, idx + d))
        self.player.set_speed(SPEEDS[idx])
        self._speed_label.setText(f"{SPEEDS[idx]:g}x")

    # ---------------- 导出 / 重命名 ----------------
    def export_list(self):
        if not self.all_items:
            return
        d, _ = QFileDialog.getSaveFileName(
            self, i18n.t("导出清单", "Export"), "筛选清单.csv", "CSV (*.csv)")
        if not d:
            return
        rows = []
        for it in self.all_items:
            rows.append({
                "文件名": it.name, "路径": it.dir, "类型": it.category,
                "星级": self.ratings.stars(it.path),
                "色标": self.ratings.label(it.path) or "",
                "拍摄时间": _fmt_date(it.date if it.date else self._ensure_date(it)),
                "大小": it.size,
            })
        exportmod.export_csv(rows, d)
        self._set_status(f"已导出：{d}")

    def batch_rename(self):
        if self.index < 0:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(i18n.t("批量重命名", "Batch rename"))
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        prefix = QLineEdit()
        prefix.setPlaceholderText(i18n.t("前缀（可选）", "Prefix (optional)"))
        start = QSpinBox()
        start.setRange(1, 999999)
        start.setValue(1)
        form.addRow(i18n.t("前缀", "Prefix"), prefix)
        form.addRow(i18n.t("起始编号", "Start number"), start)
        lay.addLayout(form)
        note = QLabel(i18n.t("将当前可见列表按顺序重命名为：前缀_序号.扩展名",
                             "Renames the visible list to: prefix_index.ext"))
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QHBoxLayout()
        ok = QPushButton(i18n.t("重命名", "Rename"))
        cancel = QPushButton(i18n.t("取消", "Cancel"))
        bb.addStretch(1)
        bb.addWidget(cancel)
        bb.addWidget(ok)
        lay.addLayout(bb)
        ok.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        if dlg.exec() != QDialog.Accepted:
            return
        n = start.value()
        for it in self.items:
            ext = Path(it.path).suffix
            newp = Path(it.dir) / f"{prefix.text()}_{n}{ext}"
            try:
                os.rename(it.path, newp)
                self.ratings.rename(it.path, str(newp))
                it.path = str(newp)
                it.name = newp.name
            except OSError:
                pass
            n += 1
        self._rebuild_view()
        self._set_status(i18n.t("重命名完成", "Renamed"))

    # ---------------- 时间轴 ----------------
    def show_timeline(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(i18n.t("时间轴", "Timeline"))
        lay = QVBoxLayout(dlg)
        tree = QTreeWidget()
        tree.setHeaderLabels([i18n.t("时间", "Time"), i18n.t("文件", "File")])
        tree.setMinimumSize(520, 460)
        from collections import defaultdict
        groups = defaultdict(list)
        for idx, it in enumerate(self.all_items):
            d = it.date if it.date is not None else self._ensure_date(it)
            key = _fmt_date(d)[:10] if d else i18n.t("未知时间", "Unknown")
            groups[key].append((idx, it))
        for key in sorted(groups.keys()):
            top = QTreeWidgetItem([key, f"{len(groups[key])} 个"])
            tree.addTopLevelItem(top)
            for idx, it in groups[key]:
                child = QTreeWidgetItem(["", _fmt_date(it.date if it.date else self._ensure_date(it))[11:] + "  " + it.name])
                child.setData(0, Qt.UserRole, idx)
                top.addChild(child)
        lay.addWidget(tree)
        tree.itemDoubleClicked.connect(lambda item, _: self._timeline_jump(item, dlg))
        dlg.exec()

    def _timeline_jump(self, item, dlg):
        idx = item.data(0, Qt.UserRole)
        if idx is not None:
            self.go_to(idx)
            dlg.accept()

    # ---------------- 临时调色 ----------------
    def show_adjust(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(i18n.t("临时调色预览", "Temporary adjustments"))
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        exp = QSlider(Qt.Horizontal)
        exp.setRange(0, 300)
        exp.setValue(int(self._adjust["exposure"] * 100))
        bri = QSlider(Qt.Horizontal)
        bri.setRange(-100, 100)
        bri.setValue(int(self._adjust["brightness"] * 100))
        tmp = QSlider(Qt.Horizontal)
        tmp.setRange(-100, 100)
        tmp.setValue(int(self._adjust["temp"] * 100))
        form.addRow(i18n.t("曝光", "Exposure"), exp)
        form.addRow(i18n.t("亮度", "Brightness"), bri)
        form.addRow(i18n.t("色温", "Temperature"), tmp)
        lay.addLayout(form)

        def apply():
            self._adjust["exposure"] = exp.value() / 100.0
            self._adjust["brightness"] = bri.value() / 100.0
            self._adjust["temp"] = tmp.value() / 100.0
            if self._is_video():
                img = self.player.current_image()
                if img is not None:
                    self._apply_adjust_and_display(img, is_frame=True)
            else:
                img = self.viewer.image()
                if img is not None:
                    self._apply_adjust_and_display(img, is_frame=False)

        exp.valueChanged.connect(lambda _: apply())
        bri.valueChanged.connect(lambda _: apply())
        tmp.valueChanged.connect(lambda _: apply())
        reset = QPushButton(i18n.t("重置", "Reset"))
        reset.clicked.connect(lambda: (exp.setValue(100), bri.setValue(0), tmp.setValue(0)))
        lay.addWidget(reset)
        dlg.exec()
        self._adjust = {"exposure": 1.0, "brightness": 0.0, "temp": 0.0}

    # ---------------- 设置 ----------------
    def _edit_shortcuts(self, out: dict):
        cur = dict(DEFAULT_SHORTCUTS)
        cur.update(self.settings.get("shortcuts", {}))
        dlg = ShortcutDialog(cur, self)
        if dlg.exec() == QDialog.Accepted:
            out.update(dlg.result_shortcuts())

    def show_settings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(i18n.t("设置", "Settings"))
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        lang = QComboBox()
        lang.addItem("中文", "zh")
        lang.addItem("English", "en")
        lang.setCurrentIndex(0 if self.settings.get("language", "zh") == "zh" else 1)
        form.addRow(i18n.t("语言 / Language", "Language"), lang)
        copy_cb = QComboBox()
        copy_cb.addItem(i18n.t("移动文件", "Move"), False)
        copy_cb.addItem(i18n.t("复制文件", "Copy"), True)
        copy_cb.setCurrentIndex(1 if self.settings.get("copy_mode", False) else 0)
        form.addRow(i18n.t("分类方式", "Classify by"), copy_cb)
        ahead = QSpinBox()
        ahead.setRange(0, 10000)
        ahead.setValue(self.preload_ahead)
        behind = QSpinBox()
        behind.setRange(0, 10000)
        behind.setValue(self.preload_behind)
        form.addRow(i18n.t("向前预加载", "Preload ahead"), ahead)
        form.addRow(i18n.t("向后预加载", "Preload behind"), behind)
        prune_cb = QComboBox()
        prune_cb.addItem(i18n.t("开启", "On"), True)
        prune_cb.addItem(i18n.t("关闭", "Off"), False)
        prune_cb.setCurrentIndex(0 if self.settings.get("prune_cache", True) else 1)
        form.addRow(i18n.t("自动清理范围外缓存", "Auto-prune cache"), prune_cb)
        loupe_follow_cb = QComboBox()
        loupe_follow_cb.addItem(i18n.t("跟随鼠标", "Follow mouse"), True)
        loupe_follow_cb.addItem(i18n.t("固定右上角", "Fixed corner"), False)
        loupe_follow_cb.setCurrentIndex(0 if self.settings.get("loupe_follow", True) else 1)
        form.addRow(i18n.t("放大镜位置", "Loupe position"), loupe_follow_cb)
        upd = QComboBox()
        upd.addItem(i18n.t("开启", "On"), True)
        upd.addItem(i18n.t("关闭", "Off"), False)
        upd.setCurrentIndex(0 if self.settings.get("check_updates", True) else 1)
        form.addRow(i18n.t("检查更新", "Check updates"), upd)
        lay.addLayout(form)

        note = QLabel(i18n.t("分类文件夹（逗号分隔，对应按键 1-9）：", "Class folders (comma-separated, keys 1-9):"))
        lay.addWidget(note)
        folders_edit = QLineEdit()
        folders_edit.setText(",".join(self.classifier.folder_name(str(i)) for i in range(1, 10)
                                      if self.classifier.folder_name(str(i)).strip()))
        lay.addWidget(folders_edit)

        bb = QHBoxLayout()
        ok = QPushButton(i18n.t("保存", "Save"))
        cancel = QPushButton(i18n.t("取消", "Cancel"))
        shk = QPushButton(i18n.t("快捷键…", "Shortcuts…"))
        bb.addWidget(shk)
        bb.addStretch(1)
        bb.addWidget(cancel)
        bb.addWidget(ok)
        lay.addLayout(bb)

        new_shortcuts = {}
        shk.clicked.connect(lambda: self._edit_shortcuts(new_shortcuts))
        ok.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        if dlg.exec() != QDialog.Accepted:
            return
        self.settings.set("language", lang.currentData())
        self.settings.set("copy_mode", bool(copy_cb.currentData()))
        self.preload_ahead = ahead.value()
        self.preload_behind = behind.value()
        self.settings.set("preload_ahead", ahead.value())
        self.settings.set("preload_behind", behind.value())
        self.settings.set("prune_cache", bool(prune_cb.currentData()))
        self.settings.set("loupe_follow", bool(loupe_follow_cb.currentData()))
        self.viewer.set_loupe_follow(bool(loupe_follow_cb.currentData()))
        self.settings.set("check_updates", bool(upd.currentData()))
        names = [s.strip() for s in folders_edit.text().split(",")]
        folders = {str(i + 1): (names[i] if i < len(names) else "")
                   for i in range(9)}
        self.settings.set("folders", folders)
        self.settings.save()
        if new_shortcuts:
            merged = dict(self.settings.get("shortcuts", {}))
            merged.update(new_shortcuts)
            self.settings.set("shortcuts", merged)
            self.settings.save()
        self.classifier.folders = {k: v for k, v in folders.items() if v}
        i18n.set_lang(lang.currentData())
        self._retranslate()
        self._set_status(i18n.t("设置已保存", "Saved"))

    # ---------------- 帮助 ----------------
    def show_help(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(i18n.t("快捷键帮助", "Shortcuts"))
        lay = QVBoxLayout(dlg)
        text = QPlainTextEdit()
        text.setPlainText(self._help_text())
        text.setReadOnly(True)
        text.setMinimumSize(580, 560)
        lay.addWidget(text)
        dlg.exec()

    def _help_text(self):
        return i18n.t(
            "键盘快捷键\n"
            "← / →        上一个 / 下一个文件\n"
            "Space         视频：播放/暂停；图片：下一个\n"
            "1 - 9         移到分类文件夹（可自定义）\n"
            "Alt+1..5      星级评分（Alt+0 清除）\n"
            "Alt+C         循环切换色标\n"
            "Z             撤销\n"
            "Del           移入回收站\n"
            "C             对比模式\n"
            "G             网格线\n"
            "H             直方图窗口\n"
            "B             过曝/欠曝警告\n"
            "M             局部放大镜\n"
            "T             时间轴视图\n"
            "E             临时调色\n"
            "I             照片信息\n"
            "J / L         视频：后退 / 前进 5 秒\n"
            "Shift+←/→     视频：精细 0.5 秒\n"
            ", / .         视频：逐帧\n"
            "[ / ]         视频：倍速\n"
            "+ / - / 0     缩放 / 适应窗口\n"
            "Ctrl+1        100% 实际像素\n"
            "R             旋转 90°\n"
            "W             RAW 白平衡切换（相机→自动→日光）\n"
            "F11 / Esc     全屏 / 退出\n"
            "Ctrl+O        打开文件夹\n"
            "Ctrl+E        导出清单\n"
            "F2            批量重命名\n"
            "F1            帮助",
            "Keyboard\n"
            "← / →        prev / next\n"
            "Space        play/pause (video); next (image)\n"
            "1 - 9        move to class folder\n"
            "Alt+1..5     rate (Alt+0 clear)\n"
            "Alt+C        cycle color label\n"
            "Z            undo\n"
            "Del          recycle bin\n"
            "C            compare\n"
            "G            grid\n"
            "H            histogram\n"
            "B            clip warning\n"
            "M            loupe\n"
            "T            timeline\n"
            "E            temp adjust\n"
            "I            info\n"
            "J / L        video -5s/+5s\n"
            ", / .        frame step\n"
            "[ / ]        speed\n"
            "+ / - / 0    zoom / fit\n"
            "Ctrl+1       100%\n"
            "R            rotate\n"
            "W            RAW white balance\n"
            "F11 / Esc    fullscreen\n"
            "Ctrl+O       open\n"
            "Ctrl+E       export\n"
            "F2           rename\n"
            "F1           help")

    # ---------------- 更新检查 ----------------
    def check_updates(self):
        if not self.settings.get("check_updates", True):
            return
        from .. import __version__

        def done(result):
            if result and result.get("is_newer"):
                r = QMessageBox.information(
                    self, i18n.t("发现新版本", "Update available"),
                    i18n.t("新版本 {0} 可用。\n是否打开下载页？", "New version {0} available.\nOpen download page?").format(result["tag"]),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if r == QMessageBox.Yes and result.get("html_url"):
                    import webbrowser
                    webbrowser.open(result["html_url"])

        import threading
        threading.Thread(target=lambda: done(updatermod.check_latest(__version__)),
                         daemon=True).start()

    # ---------------- 键盘 ----------------
    def _matches(self, event, name):
        s = self.settings.get("shortcuts", {}).get(name) or DEFAULT_SHORTCUTS.get(name)
        if not s:
            return False
        try:
            return QKeySequence(event.keyCombination()) == QKeySequence(s)
        except Exception:
            return False

    def keyPressEvent(self, event):
        k = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)
        alt = bool(mods & Qt.AltModifier)

        # 评分：Alt+1..5, Alt+0
        if alt:
            if k == Qt.Key_1:
                self.set_stars(1); return
            if k == Qt.Key_2:
                self.set_stars(2); return
            if k == Qt.Key_3:
                self.set_stars(3); return
            if k == Qt.Key_4:
                self.set_stars(4); return
            if k == Qt.Key_5:
                self.set_stars(5); return
            if k == Qt.Key_0:
                self.set_stars(0); return
            if k == Qt.Key_C:
                self.cycle_label(); return

        if ctrl and k == Qt.Key_1:
            self.viewer.set_actual(); return

        # 可配置快捷键
        if self._matches(event, "open"):
            self.open_folder(); return
        if self._matches(event, "prev"):
            self.prev_file(); return
        if self._matches(event, "next"):
            self.next_file(); return
        if self._matches(event, "play"):
            self._on_space(); return
        if self._matches(event, "undo"):
            self.undo(); return
        if self._matches(event, "info"):
            self.show_info(); return
        if self._matches(event, "help"):
            self.show_help(); return
        if self._matches(event, "delete"):
            self.delete_current(); return
        if self._matches(event, "compare"):
            self.toggle_compare(); return
        if self._matches(event, "grid"):
            self.toggle_grid(); return
        if self._matches(event, "histogram"):
            self.toggle_histogram(); return
        if self._matches(event, "clip"):
            self.toggle_clip(); return
        if self._matches(event, "loupe"):
            self.toggle_loupe(); return
        if self._matches(event, "timeline"):
            self.show_timeline(); return
        if self._matches(event, "adjust"):
            self.show_adjust(); return
        if self._matches(event, "export"):
            self.export_list(); return
        if self._matches(event, "rename"):
            self.batch_rename(); return
        if self._matches(event, "fullscreen"):
            self._toggle_fullscreen(); return
        if self._matches(event, "burst"):
            self.toggle_burst(); return

        if k == Qt.Key_W and not ctrl and not alt:
            self.cycle_raw_wb(); return

        # 分类 1-9（含小键盘数字，NumLock 开）
        if not ctrl and not alt:
            ki = int(k)
            if 0x31 <= ki <= 0x39:
                self.classify(ki - 0x30)
                return

        # 视频控制（固定键）
        if k == Qt.Key_J and self._is_video():
            self.player.seek(self.player.position() - 5.0); return
        if k == Qt.Key_L and self._is_video():
            self.player.seek(self.player.position() + 5.0); return
        if k == Qt.Key_Comma and self._is_video():
            self.player.step(-1); return
        if k == Qt.Key_Period and self._is_video():
            self.player.step(1); return
        if k == Qt.Key_BracketLeft and self._is_video():
            self._change_speed(-1); return
        if k == Qt.Key_BracketRight and self._is_video():
            self._change_speed(1); return
        if k in (Qt.Key_Plus, Qt.Key_Equal):
            self.viewer.zoom_in(); return
        if k == Qt.Key_Minus:
            self.viewer.zoom_out(); return
        if k == Qt.Key_0:
            self.viewer.set_fit(); return
        if k == Qt.Key_R:
            self.viewer.rotate(-90 if shift else 90); return
        if k == Qt.Key_Escape:
            if self.isFullScreen():
                self.showNormal()
            return
        super().keyPressEvent(event)

    def _toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # ---------------- 照片信息 ----------------
    def show_info(self):
        if self.index < 0 or self.index >= len(self.items):
            return
        rows = self._collect_info(self.items[self.index])
        dlg = QDialog(self)
        dlg.setWindowTitle(i18n.t("照片信息", "Info"))
        lay = QVBoxLayout(dlg)
        tbl = QTableWidget(len(rows), 2)
        tbl.setHorizontalHeaderLabels([i18n.t("项目", "Item"), i18n.t("值", "Value")])
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        tbl.setSelectionMode(QTableWidget.NoSelection)
        for i, (kk, vv) in enumerate(rows):
            tbl.setItem(i, 0, QTableWidgetItem(kk))
            tbl.setItem(i, 1, QTableWidgetItem(str(vv)))
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        tbl.setMinimumSize(520, 400)
        lay.addWidget(tbl)
        dlg.exec()

    def _collect_info(self, item: FileItem):
        rows: list[tuple[str, str]] = []
        p = Path(item.path)
        size = item.size
        kind = {"video": i18n.t("视频", "Video"), "raw": "RAW",
                "image": i18n.t("图片", "Photo")}.get(item.category, item.category)
        rows.append((i18n.t("文件名", "Name"), item.name))
        rows.append((i18n.t("类型", "Type"), kind))
        rows.append((i18n.t("路径", "Path"), str(p.parent)))
        rows.append((i18n.t("文件大小", "Size"), _fmt_size(size)))
        d = item.date if item.date is not None else self._ensure_date(item)
        if d:
            rows.append((i18n.t("拍摄时间", "Taken"), _fmt_date(d)))
        stars = self.ratings.stars(item.path)
        if stars:
            rows.append((i18n.t("星级", "Rating"), "★" * stars))
        if item.is_video:
            meta = self.meta_cache.get(item.path)
            if meta is None:
                try:
                    meta = video.probe_video(item.path)
                    self.meta_cache[item.path] = meta
                except Exception:
                    meta = None
            if meta:
                rows.append((i18n.t("分辨率", "Resolution"),
                             f"{meta['width']}×{meta['height']}"))
                rows.append((i18n.t("帧率", "FPS"), f"{meta['fps']:.2f} fps"))
                rows.append((i18n.t("时长", "Duration"), _fmt_time(meta.get("duration") or 0)))
                rows.append((i18n.t("编码", "Codec"), meta.get("codec") or "—"))
                rows.append((i18n.t("像素格式", "Pix fmt"), meta.get("pix_fmt") or "—"))
                rows.append((i18n.t("色彩矩阵", "Matrix"), meta.get("color_space") or i18n.t("默认", "default")))
                rows.append((i18n.t("传递函数", "Transfer"), meta.get("color_transfer") or i18n.t("默认", "default")))
                rows.append((i18n.t("基色", "Primaries"), meta.get("color_primaries") or i18n.t("默认", "default")))
                rows.append((i18n.t("旋转", "Rotation"), f"{meta.get('rotation') or 0}°"))
        else:
            info = self.image_info.get(item.path)
            if info and info.get("width"):
                rows.append((i18n.t("分辨率", "Resolution"),
                             f"{info['width']}×{info['height']}"))
                rows.append((i18n.t("格式", "Format"), info.get("format") or "—"))
                rows.append((i18n.t("色彩", "Color"), info.get("color") or "sRGB"))
            if item.is_raw:
                rows.append((i18n.t("解码", "Decode"), "libraw · 相机白平衡 → sRGB"))
            else:
                for kk, vv in imageload.read_exif(item.path).items():
                    rows.append((kk, vv))
        return rows

    # ---------------- 关闭 ----------------
    def shutdown(self):
        self.player.stop()
        try:
            self.preloader.stop()
        except Exception:
            pass
        if self._scan_worker is not None:
            self._scan_worker.terminate()

    def closeEvent(self, event):
        self.shutdown()
        self.settings.set("last_index", self.index)
        if self.items:
            self.settings.set("last_folder", str(Path(self.items[0].dir)))
        self.settings.set("window", {"w": self.width(), "h": self.height(),
                                     "fullscreen": self.isFullScreen()})
        self.settings.set("splitter", self.splitter.sizes())
        self.settings.save()
        super().closeEvent(event)
