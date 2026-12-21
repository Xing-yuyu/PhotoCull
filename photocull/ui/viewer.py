"""媒体查看器部件：缩放、平移、旋转、适应窗口，以及网格线、过曝警告、局部放大镜。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTransform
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
        self._grid = False
        self._grid_type = "thirds"
        self._clip_overlay: QImage | None = None
        self._loupe = False
        self._loupe_follow = True
        self._mouse = QPointF(0, 0)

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

    def _transform(self) -> QTransform:
        w = self._image.width() if self._image else 1
        h = self._image.height() if self._image else 1
        scale = self.current_scale()
        t = QTransform()
        t.translate(self.width() / 2 + self._pan.x(), self.height() / 2 + self._pan.y())
        t.scale(scale, scale)
        if self._rotation:
            t.rotate(self._rotation)
        t.translate(-w / 2, -h / 2)
        return t

    def image_coord_at(self, pos: QPointF) -> QPointF | None:
        if not self._image:
            return None
        inv, ok = self._transform().inverted()
        if not ok:
            return None
        return inv.map(pos)

    # ---------------- 设置内容 ----------------
    def set_image(self, img: QImage | None, rotation: int = 0):
        self._image = img
        self._rotation = int(rotation) % 360
        if self._fit:
            self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self._clip_overlay = None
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
        self._clip_overlay = None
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

    # ---------------- 叠加层 ----------------
    def set_grid(self, enabled: bool, grid_type: str = "thirds"):
        self._grid = enabled
        self._grid_type = grid_type
        self.update()

    def set_clip_overlay(self, overlay: QImage | None):
        self._clip_overlay = overlay
        self.update()

    def set_loupe(self, enabled: bool):
        self._loupe = enabled
        self.update()

    def set_loupe_follow(self, enabled: bool):
        self._loupe_follow = enabled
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
        if self._clip_overlay is not None and not self._clip_overlay.isNull():
            p.setOpacity(0.55)
            p.drawImage(QPointF(-w / 2, -h / 2), self._clip_overlay)
            p.setOpacity(1.0)
        p.resetTransform()

        if self._grid:
            self._draw_grid(p)
        if self._loupe:
            self._draw_loupe(p)

    def _draw_grid(self, p: QPainter):
        r = self.rect()
        pen = QPen(QColor(255, 255, 255, 70), 1)
        p.setPen(pen)
        if self._grid_type == "thirds":
            for i in (1, 2):
                x = r.width() * i / 3
                y = r.height() * i / 3
                p.drawLine(QPointF(x, 0), QPointF(x, r.height()))
                p.drawLine(QPointF(0, y), QPointF(r.width(), y))
        elif self._grid_type == "center":
            p.drawLine(QPointF(r.width() / 2, 0), QPointF(r.width() / 2, r.height()))
            p.drawLine(QPointF(0, r.height() / 2), QPointF(r.width(), r.height() / 2))
        elif self._grid_type == "cross":
            self._draw_grid_center(p)
            p.drawLine(QPointF(r.width() / 2, 0), QPointF(r.width() / 2, r.height()))
            p.drawLine(QPointF(0, r.height() / 2), QPointF(r.width(), r.height() / 2))

    def _draw_grid_center(self, p: QPainter):
        pass

    def _draw_loupe(self, p: QPainter):
        ic = self.image_coord_at(self._mouse)
        if ic is None or not self._image:
            return
        box = 180.0                      # 显示框边长（屏幕像素）
        # 放大镜倍率：相对当前画面放大 2 倍，且不低于 100%（实际像素）
        ls = max(self.current_scale() * 2.0, 1.0)
        sw = box / ls                    # 源区域边长（图像像素）
        src = QRectF(ic.x() - sw / 2.0, ic.y() - sw / 2.0, sw, sw)
        # 裁剪到图像内
        src = src.intersected(QRectF(0, 0, self._image.width(), self._image.height()))
        if src.isEmpty():
            return
        dw = src.width() * ls
        dh = src.height() * ls
        if self._loupe_follow:
            # 跟随鼠标：放大镜就近显示在鼠标旁，避免视线来回移动
            mx, my = self._mouse.x(), self._mouse.y()
            x = mx + 20
            y = my + 20
            if x + dw > self.width():
                x = mx - 20 - dw
            if y + dh > self.height():
                y = my - 20 - dh
            x = max(0.0, min(x, self.width() - dw))
            y = max(0.0, min(y, self.height() - dh))
        else:
            x = self.width() - dw - 12
            y = 12.0
        dst = QRectF(x, y, dw, dh)
        p.setPen(QPen(QColor(255, 255, 255, 180), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(dst)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawImage(dst, self._image, src)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        # 中心十字
        p.setPen(QPen(QColor(255, 60, 60, 220), 1))
        cx, cy = dst.center().x(), dst.center().y()
        p.drawLine(QPointF(cx - 8, cy), QPointF(cx + 8, cy))
        p.drawLine(QPointF(cx, cy - 8), QPointF(cx, cy + 8))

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
        self._mouse = event.position()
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
