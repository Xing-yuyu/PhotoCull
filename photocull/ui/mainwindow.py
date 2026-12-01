"""主窗口：整合查看器、胶片条、分类与播放控制。"""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHeaderView, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QSplitter,
    QTableWidget, QTableWidgetItem, QToolBar, QVBoxLayout, QWidget,
)

from .. import formats, imageload, video
from ..cache import ImageCache, Preloader
from ..classify import CLASS_KEYS, Classifier
from ..model import FileItem
from ..videoplayer import VideoPlayer
from .viewer import MediaView

SPEEDS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0]

HELP_TEXT = """\
键盘快捷键
────────────
← / →        上一个 / 下一个文件
Space         视频：播放/暂停；图片：下一个
1 / 2 / 3     移到 废片 / 非正式 / 可用（并自动下一个）
Z             撤销上次分类（移回原处）
I             查看照片信息（EXIF / 视频参数）
J / L         视频：后退 / 前进 5 秒
Shift+←/→     视频：精细后退 / 前进 0.5 秒
, / .         视频：逐帧后退 / 前进
[ / ]         视频：减速 / 加速（0.25x – 8x）
+ / -         放大 / 缩小
0             适应窗口
Ctrl+1        100%（实际像素）
双击 / 拖拽    切换适应·100% / 平移
R / Shift+R   图片：顺时针 / 逆时针旋转 90°
F11 / Esc     全屏 / 退出全屏
Ctrl+O        打开文件夹
H             显示本帮助

分类说明
────────────
分类时会在素材文件所在目录下创建三个子文件夹：
  废片 / 非正式 / 可用
文件被移动到对应子文件夹，并自动跳到下一个素材。
"""


def _fmt_time(sec: float) -> str:
    sec = max(0, int(round(sec)))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class MainWindow(QMainWindow):
    def __init__(self, max_memory=None, preload=100):
        super().__init__()
        self.setWindowTitle("照片视频筛选器 PhotoCull")
        self.resize(1360, 860)

        self.preload_count = max(0, int(preload))
        self.items: list[FileItem] = []
        self.index = -1
        self._by_path: dict[str, int] = {}
        self._cur_meta = None
        self._cur_rotation = 0
        self.image_info: dict[str, dict] = {}
        self.posters: dict[str, object] = {}
        self._undo_stack: list[tuple[int, FileItem]] = []

        self.cache = ImageCache(budget_bytes=max_memory)
        self.meta_cache: dict[str, dict] = {}
        self.classifier = Classifier()
        self.player = VideoPlayer(self)

        self._build_ui()
        self.preloader = Preloader(self.cache, self.meta_cache, self)
        self._connect()
        self._set_status("打开文件夹开始筛选（Ctrl+O）")

    # ---------------- UI ----------------
    def _build_ui(self):
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.viewer = MediaView()
        self.splitter.addWidget(self.viewer)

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
        self.splitter.setSizes([720, 120])
        lay.addWidget(self.splitter)
        self.setCentralWidget(central)

        tb = QToolBar("主工具栏")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)

        self._act_open = tb.addAction("打开文件夹")
        tb.addSeparator()
        self._act_prev = tb.addAction("◀ 上一个")
        self._act_next = tb.addAction("下一个 ▶")
        tb.addSeparator()
        self._act_play = tb.addAction("▶ 播放")
        self._act_slower = tb.addAction("减速")
        self._speed_label = QLabel("1.0x")
        self._speed_label.setMinimumWidth(44)
        tb.addWidget(self._speed_label)
        self._act_faster = tb.addAction("加速")
        tb.addSeparator()
        self._act_zoomout = tb.addAction("缩小 -")
        self._act_fit = tb.addAction("适应 0")
        self._act_zoomin = tb.addAction("放大 +")
        tb.addSeparator()
        self._act_rot = tb.addAction("旋转 R")
        tb.addSeparator()
        self._act_waste = tb.addAction("废片 [1]")
        self._act_informal = tb.addAction("非正式 [2]")
        self._act_usable = tb.addAction("可用 [3]")
        tb.addSeparator()
        self._act_undo = tb.addAction("撤销 Z")
        tb.addSeparator()
        self._act_help = tb.addAction("帮助 H")

        self._status_main = QLabel("")
        self._status_main.setMinimumWidth(360)
        self._status_time = QLabel("")
        self.statusBar().addWidget(self._status_main, 1)
        self.statusBar().addPermanentWidget(self._status_time)

    def _connect(self):
        self._act_open.triggered.connect(self.open_folder)
        self._act_prev.triggered.connect(self.prev_file)
        self._act_next.triggered.connect(self.next_file)
        self._act_play.triggered.connect(self._toggle_play)
        self._act_slower.triggered.connect(lambda: self._change_speed(-1))
        self._act_faster.triggered.connect(lambda: self._change_speed(1))
        self._act_zoomout.triggered.connect(self.viewer.zoom_out)
        self._act_zoomin.triggered.connect(self.viewer.zoom_in)
        self._act_fit.triggered.connect(self.viewer.set_fit)
        self._act_rot.triggered.connect(lambda: self.viewer.rotate(90))
        self._act_waste.triggered.connect(lambda: self.classify(1))
        self._act_informal.triggered.connect(lambda: self.classify(2))
        self._act_usable.triggered.connect(lambda: self.classify(3))
        self._act_undo.triggered.connect(self.undo)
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

    # ---------------- 打开文件夹 ----------------
    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "选择素材文件夹")
        if not d:
            return
        self.open_path(d)

    def open_path(self, path: str):
        files = formats.scan_folder(path, recursive=True)
        if not files:
            QMessageBox.information(self, "提示",
                                    f"该文件夹下没有可预览的图片或视频：\n{path}")
            return
        self._load_items([FileItem(str(p)) for p in files])

    def _load_items(self, items: list[FileItem]):
        self.player.stop()
        self.viewer.clear()
        self.cache.clear()
        self.meta_cache.clear()
        self.posters.clear()
        self.image_info.clear()
        self.classifier.history.clear()
        self._undo_stack.clear()
        self._cur_meta = None
        self.items = items
        self.filmstrip.clear()
        for it in items:
            self.filmstrip.addItem(QListWidgetItem(it.name))
        self._rebuild_index()
        if items:
            self.index = 0
            self.go_to(0)
        else:
            self.index = -1
            self._set_status("无文件")

    # ---------------- 导航 ----------------
    def go_to(self, i: int):
        n = len(self.items)
        if n == 0:
            self.index = -1
            self.viewer.clear()
            self._set_status("无文件")
            return
        i = max(0, min(i, n - 1))
        self.index = i
        self.player.stop()
        self._act_play.setText("▶ 播放")
        self._speed_label.setText("1.0x")
        self.viewer.clear()
        self._cur_meta = None
        item = self.items[i]
        self._select_strip(i)
        self._update_wanted()
        if item.is_video:
            self._show_video(item)
        else:
            self._show_image(item)
        self._preload_neighbors()

    def prev_file(self):
        self.go_to(self.index - 1)

    def next_file(self):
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

    def _rebuild_index(self):
        self._by_path = {str(it.path): i for i, it in enumerate(self.items)}

    # ---------------- 显示 ----------------
    def _base_status(self) -> str:
        if self.index < 0 or self.index >= len(self.items):
            return ""
        return f"{self.index + 1}/{len(self.items)}  ·  {self.items[self.index].label()}"

    def _set_status(self, text: str):
        self._status_main.setText(text)

    def _show_done(self):
        self.viewer.show_loading("筛完啦~休息一下吧~\n\n（Ctrl+O 打开新的文件夹继续）")
        self._set_status("全部筛选完成，休息一下吧~  按 Ctrl+O 打开新文件夹")

    @staticmethod
    def _fmt_size(n: int) -> str:
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024 or unit == "TB":
                return f"{n} B" if unit == "B" else f"{n:.1f} {unit}"
            n /= 1024
        return f"{n} B"

    def _collect_info(self, item: FileItem):
        rows: list[tuple[str, str]] = []
        p = Path(item.path)
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        kind = {"video": "视频", "raw": "RAW", "image": "图片"}.get(
            item.category, item.category)
        rows.append(("文件名", item.name))
        rows.append(("类型", kind))
        rows.append(("路径", str(p.parent)))
        rows.append(("文件大小", self._fmt_size(size)))

        if item.is_video:
            meta = self.meta_cache.get(item.path)
            if meta is None:
                try:
                    meta = video.probe_video(item.path)
                    self.meta_cache[item.path] = meta
                except Exception:
                    meta = None
            if meta:
                rows.append(("分辨率", f"{meta['width']}×{meta['height']}"))
                rows.append(("帧率", f"{meta['fps']:.2f} fps"))
                rows.append(("时长", _fmt_time(meta.get("duration") or 0)))
                rows.append(("编码", meta.get("codec") or "—"))
                rows.append(("像素格式", meta.get("pix_fmt") or "—"))
                rows.append(("色彩矩阵", meta.get("color_space") or "默认"))
                rows.append(("传递函数", meta.get("color_transfer") or "默认"))
                rows.append(("基色", meta.get("color_primaries") or "默认"))
                rows.append(("范围", meta.get("color_range") or "默认"))
                rows.append(("旋转", f"{meta.get('rotation') or 0}°"))
                rows.append(("HDR", "是（自动色调映射）" if meta.get("is_hdr") else "否"))
        else:
            info = self.image_info.get(item.path)
            if info and info.get("width"):
                rows.append(("分辨率", f"{info['width']}×{info['height']}"))
                rows.append(("格式", info.get("format") or "—"))
                rows.append(("色彩", info.get("color") or "sRGB"))
            if item.is_raw:
                rows.append(("解码", "libraw · 相机白平衡 → sRGB"))
            else:
                for k, v in imageload.read_exif(item.path).items():
                    rows.append((k, v))
        return rows

    def show_info(self):
        if self.index < 0 or self.index >= len(self.items):
            return
        rows = self._collect_info(self.items[self.index])
        dlg = QDialog(self)
        dlg.setWindowTitle("照片信息")
        lay = QVBoxLayout(dlg)
        tbl = QTableWidget(len(rows), 2)
        tbl.setHorizontalHeaderLabels(["项目", "值"])
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        tbl.setSelectionMode(QTableWidget.NoSelection)
        for i, (k, v) in enumerate(rows):
            tbl.setItem(i, 0, QTableWidgetItem(k))
            tbl.setItem(i, 1, QTableWidgetItem(str(v)))
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        tbl.setMinimumSize(520, 400)
        lay.addWidget(tbl)
        dlg.exec()

    def _show_image(self, item: FileItem):
        img = self.cache.get(item.path)
        if img is not None:
            self.viewer.set_image(img, 0)
            info = self.image_info.get(item.path)
            desc = self._describe_image(info, img)
            self._set_status(f"{self._base_status()}  ·  {desc}")
        else:
            self.viewer.show_loading("解码中…")
            self._set_status(f"{self._base_status()}  ·  解码中…")
            self.preloader.submit_image(0, item.path)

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
        poster = self.posters.get(item.path)
        self.player.load(meta, poster)
        self._speed_label.setText("1.0x")
        if poster is not None:
            self.viewer.set_image(poster, self._cur_rotation)
            self._set_status(f"{self._base_status()}  ·  {self._describe_video(meta)}")
        else:
            self.viewer.show_loading("加载视频首帧…")
            self._set_status(f"{self._base_status()}  ·  {self._describe_video(meta)}  ·  加载首帧…")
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
        lo = max(0, self.index - self.preload_count)
        hi = min(len(self.items), self.index + self.preload_count + 1)
        for j in range(lo, hi):
            paths.add(str(self.items[j].path))
        self.preloader.set_wanted(paths)

    def _preload_neighbors(self):
        self._update_wanted()
        n = len(self.items)
        lo = max(0, self.index - self.preload_count)
        hi = min(n, self.index + self.preload_count + 1)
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
        # 胶片条缩略图窗口（比预加载窗口更小；近处缩略图优先生成）
        tlo = max(0, self.index - 30)
        thi = min(n, self.index + 31)
        for j in range(tlo, thi):
            it = self.filmstrip.item(j)
            if it is not None and it.icon().isNull():
                self.preloader.submit_thumb(10 + abs(j - self.index),
                                            self.items[j].path)

    # ---------------- 信号处理 ----------------
    def _on_frame(self, img):
        if self._is_video():
            self.viewer.set_frame(img, self._cur_rotation)

    def _on_position(self, sec: float):
        dur = self._cur_meta.get("duration", 0) if self._cur_meta else 0
        self._status_time.setText(
            f"{_fmt_time(sec)} / {_fmt_time(dur)}   {self.player.speed():.2f}x")

    def _on_play_state(self, playing: bool):
        self._act_play.setText("⏸ 暂停" if playing else "▶ 播放")

    def _set_strip_icon(self, path, img):
        idx = self._by_path.get(path)
        if idx is None or not (0 <= idx < self.filmstrip.count()):
            return
        it = self.filmstrip.item(idx)
        if it is None or not it.icon().isNull():
            return
        pm = QPixmap.fromImage(img)
        if pm.width() > 96 or pm.height() > 96:
            pm = pm.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        it.setIcon(QIcon(pm))

    def _on_image_ready(self, path, img, info):
        self.image_info[path] = info
        self._set_strip_icon(path, img)
        if self.index >= 0 and self.items[self.index].path == path:
            self.viewer.set_image(img, 0)
            self._set_status(f"{self._base_status()}  ·  {self._describe_image(info, img)}")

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
            self.viewer.show_loading("加载失败")
            self._set_status(f"{self._base_status()}  ·  加载失败：{err}")

    # ---------------- 分类 ----------------
    def classify(self, key: int):
        if self.index < 0 or self.index >= len(self.items):
            return
        item = self.items[self.index]
        # 先停止播放并释放视频文件句柄，避免「移动失败」导致按键无反应
        self.player.stop()
        newpath = None
        err = None
        tries = 12 if item.is_video else 1
        for _ in range(tries):
            newpath, err = self.classifier.move_to(item.path, CLASS_KEYS[key])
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
        self.cache.remove(item.path)
        self.meta_cache.pop(item.path, None)
        self.posters.pop(item.path, None)
        self.image_info.pop(item.path, None)
        del self.items[self.index]
        self.filmstrip.takeItem(self.index)
        self._rebuild_index()
        folder = self.classifier.folder_name(CLASS_KEYS[key])
        self._set_status(f"{item.name}  →  {folder}/")
        if not self.items:
            self.index = -1
            self._show_done()
            self._status_time.setText("")
            return
        if self.index >= len(self.items):
            self.index = len(self.items) - 1
        self.go_to(self.index)

    def undo(self):
        if not self._undo_stack:
            self._set_status("没有可撤销的操作")
            return
        restored, err = self.classifier.undo_last()
        if err:
            self._set_status(f"撤销失败：{err}")
            return
        idx, item = self._undo_stack.pop()
        new_item = FileItem(restored, item.category)
        pos = min(idx, len(self.items))
        self.items.insert(pos, new_item)
        self.filmstrip.insertItem(pos, QListWidgetItem(new_item.name))
        self._rebuild_index()
        self.go_to(pos)
        self._set_status(f"已撤销：{new_item.name}")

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

    # ---------------- 全屏 / 帮助 ----------------
    def _toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def shutdown(self):
        self.player.stop()
        try:
            self.preloader.stop()
        except Exception:
            pass

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def show_help(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("快捷键帮助")
        lay = QVBoxLayout(dlg)
        text = QPlainTextEdit()
        text.setPlainText(HELP_TEXT)
        text.setReadOnly(True)
        text.setMinimumSize(560, 520)
        lay.addWidget(text)
        dlg.exec()

    # ---------------- 键盘 ----------------
    def keyPressEvent(self, event):
        k = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)

        if ctrl and k == Qt.Key_O:
            self.open_folder()
            return
        if ctrl and k == Qt.Key_1:
            self.viewer.set_actual()
            return
        if k == Qt.Key_Left:
            if shift and self._is_video():
                self.player.seek(self.player.position() - 0.5)
            else:
                self.prev_file()
            return
        if k == Qt.Key_Right:
            if shift and self._is_video():
                self.player.seek(self.player.position() + 0.5)
            else:
                self.next_file()
            return
        if k == Qt.Key_Space:
            self._on_space()
            return
        if k == Qt.Key_1:
            self.classify(1)
            return
        if k == Qt.Key_2:
            self.classify(2)
            return
        if k == Qt.Key_3:
            self.classify(3)
            return
        if k == Qt.Key_Z:
            self.undo()
            return
        if k == Qt.Key_J and self._is_video():
            self.player.seek(self.player.position() - 5.0)
            return
        if k == Qt.Key_L and self._is_video():
            self.player.seek(self.player.position() + 5.0)
            return
        if k == Qt.Key_Comma and self._is_video():
            self.player.step(-1)
            return
        if k == Qt.Key_Period and self._is_video():
            self.player.step(1)
            return
        if k == Qt.Key_BracketLeft and self._is_video():
            self._change_speed(-1)
            return
        if k == Qt.Key_BracketRight and self._is_video():
            self._change_speed(1)
            return
        if k in (Qt.Key_Plus, Qt.Key_Equal):
            self.viewer.zoom_in()
            return
        if k == Qt.Key_Minus:
            self.viewer.zoom_out()
            return
        if k == Qt.Key_0:
            self.viewer.set_fit()
            return
        if k == Qt.Key_R:
            self.viewer.rotate(-90 if shift else 90)
            return
        if k == Qt.Key_F11:
            self._toggle_fullscreen()
            return
        if k == Qt.Key_Escape:
            if self.isFullScreen():
                self.showNormal()
            return
        if k == Qt.Key_I:
            self.show_info()
            return
        if k == Qt.Key_H:
            self.show_help()
            return
        super().keyPressEvent(event)
