"""媒体查看器部件：缩放、平移、旋转、适应窗口。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QWidget


class MediaView(QWidget):
    zoomChanged = Signal(float)   # 当前缩放百分比（相对实际像素）
    fitChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(160, 120)
        self.setFocusPolicy(Qt.StrongFocus)
        self._image: QImage | None = None
        self._rotation = 0
        self._zoom = 1.0       # 相对 fit 的倍率（fit 模式下忽略）
        self._fit = True
        self._pan = QPointF(0, 0)
        self._drag_origin = None
        self._pan_origin = QPointF(0, 0)
        self._placeholder = "打开文件夹开始筛选\n（快捷键 H 查看帮助）"

    # ---------------- 属性 ----------------
    def image(self):
        return self._image

    def rotation(self) -> int:
        return self._rotation

    def is_fit(self) -> bool:
        return self._fit

    def _fit_scale(self) -> float:
        if not self._image or self._image.isNull():
            return 1.0
        w, h = self._image.width(), self._image.height()
        rw, rh = (h, w) if self._rotation in (90, 270) else (w, h)
        vw, vh = self.width(), self.height()
        if vw <= 0 or vh <= 0:
            return 1.0
        return min(vw / rw, vh / rh)

    def current_scale(self) -> float:
        fs = self._fit_scale()
        return fs * (1.0 if self._fit else self._zoom)

    def zoom_percent(self) -> float:
        return self.current_scale() * 100.0

    # ---------------- 设置内容 ----------------
    def set_image(self, img: QImage | None, rotation: int = 0):
        self._image = img
        self._rotation = int(rotation) % 360
        if self._fit:
            self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self.update()

    def set_frame(self, img: QImage, rotation: int | None = None):
        """播放视频时替换帧，保留缩放/平移状态。"""
        self._image = img
        if rotation is not None:
            self._rotation = int(rotation) % 360
        self.update()

    def set_rotation(self, deg: int):
        self._rotation = int(deg) % 360
        self.update()

    def rotate(self, delta: int):
        self._rotation = (self._rotation + int(delta)) % 360
        self.update()

    def clear(self):
        self._image = None
        self._rotation = 0
        self.update()

    def show_loading(self, text: str = "加载中…"):
        self._image = None
        self._rotation = 0
        self._placeholder = text
        self.update()

    def set_placeholder(self, text: str):
        self._placeholder = text
        if not self._image:
            self.update()

    # ---------------- 缩放 ----------------
    def set_fit(self):
        self._fit = True
        self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self.update()
        self.fitChanged.emit(True)
        self.zoomChanged.emit(self.zoom_percent())

    def set_actual(self):
        if not self._image:
            return
        self._fit = False
        fs = self._fit_scale()
        self._zoom = 1.0 / fs if fs > 0 else 1.0
        self.update()
        self.fitChanged.emit(False)
        self.zoomChanged.emit(self.zoom_percent())

    def toggle_fit_actual(self):
        self.set_actual() if self._fit else self.set_fit()

    def zoom_step(self, factor: float):
        if not self._image:
            return
        self._fit = False
        self._zoom = max(0.01, min(100.0, self._zoom * factor))
        self.update()
        self.fitChanged.emit(False)
        self.zoomChanged.emit(self.zoom_percent())

    def zoom_in(self):
        self.zoom_step(1.25)

    def zoom_out(self):
        self.zoom_step(0.8)

    # ---------------- 事件 ----------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(22, 22, 26))
        if not self._image or self._image.isNull():
            p.setPen(QColor(150, 150, 158))
            f = p.font()
            f.setPointSize(12)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, self._placeholder)
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self._image.width(), self._image.height()
        scale = self.current_scale()
        p.translate(self.width() / 2, self.height() / 2)
        p.translate(self._pan.x(), self._pan.y())
        p.scale(scale, scale)
        if self._rotation:
            p.rotate(self._rotation)
        p.drawImage(QPointF(-w / 2, -h / 2), self._image)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            return
        self.zoom_step(1.25 if delta > 0 else 0.8)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_origin = event.position()
            self._pan_origin = QPointF(self._pan)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag_origin is not None:
            d = event.position() - self._drag_origin
            self._pan = QPointF(self._pan_origin.x() + d.x(),
                                self._pan_origin.y() + d.y())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_origin = None
            self.setCursor(Qt.ArrowCursor)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_fit_actual()
