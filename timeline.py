from PySide6.QtCore import Qt, QRectF, QPointF, QLineF, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QFont, QPolygonF
from PySide6.QtWidgets import QWidget
import numpy as np


def clock(seconds):
    m, ms = divmod(round(seconds*1000), 60000)
    return f'{m:02}:{ms//1000:02}.{ms%1000:03}'


class Wave(QWidget):
    changed = Signal()
    seek = Signal()
    zoomed = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(175)
        self.setCursor(Qt.CrossCursor)
        self.x = self.cache = None
        self.pos = self.a = self.b = self.left = 0
        self.span = 1
        self.marks = ()
        self.active = (0, 0)

    def load(self, x, rate, marks, pos):
        self.x, self.rate, self.marks = x, rate, marks
        self.pos = self.a = self.b = pos
        self.left, self.span = 0, len(x)
        self.refresh()

    def refresh(self):
        self.cache = None
        self.changed.emit()
        self.update()

    def pixel(self, sample):
        return round((sample-self.left)*self.width()/self.span)

    def sample(self, e):
        return self.left + round(self.span*max(0, min(1, e.position().x()/self.width())))

    def mousePressEvent(self, e):
        if self.x is None:
            return
        self.seek.emit()
        self.pos = self.anchor = self.a = self.b = self.sample(e)
        self.changed.emit()
        self.update()

    def mouseMoveEvent(self, e):
        if self.x is not None and e.buttons() & Qt.LeftButton:
            self.a, self.b = sorted((self.anchor, self.sample(e)))
            self.pos = self.a
            self.changed.emit()
            self.update()

    def wheelEvent(self, e):
        if self.x is not None:
            self.zoomed.emit(2 if e.angleDelta().y()>0 else .5)

    def background(self):
        w, h = self.width(), self.height()
        pix = QPixmap(self.size())
        pix.fill(QColor('#10161d'))
        p = QPainter(pix)
        p.setFont(QFont('Consolas', 9))
        for i in range(10):
            k = w*i//10
            p.setPen(QColor('#26303b'))
            p.drawLine(k, 26, k, h)
            p.setPen(QColor('#94a4b7'))
            p.drawText(k+5, 17, clock((self.left+self.span*i/10)/self.rate))
        x = self.x[self.left:self.left+self.span]
        mid = (h+25)/2
        p.setPen(QColor('#34565a'))
        p.drawLine(0, int(mid), w, int(mid))
        bounds = np.linspace(0, len(x), w, endpoint=False, dtype=int)
        hi = np.maximum.reduceat(x, bounds, axis=0).max(axis=1)
        lo = np.minimum.reduceat(x, bounds, axis=0).min(axis=1)
        scale = (h-45)*.5
        p.setPen(QPen(QColor('#59ddc4'), 1))
        p.drawLines([QLineF(i, mid-hi[i]*scale, i, mid-lo[i]*scale+1) for i in range(w)])
        p.end()
        return pix

    def paintEvent(self, e):
        p = QPainter(self)
        if self.x is None:
            p.fillRect(self.rect(), QColor('#10161d'))
            p.setPen(QPen(QColor('#59ddc4'), 4, Qt.SolidLine, Qt.RoundCap))
            for i, v in enumerate([4, 10, 18, 8, 14, 6, 3]):
                k = self.width()//2+(i-3)*8
                y = self.height()//2-38
                p.drawLine(k, y-v, k, y+v)
            p.setPen(QColor('#e8eef5'))
            p.setFont(QFont('Yu Gothic UI', 14, QFont.Bold))
            p.drawText(self.rect().translated(0, 9), Qt.AlignCenter, '音声ファイルをここにドロップ')
            p.setFont(QFont('Segoe UI', 10))
            p.setPen(QColor('#92a2b5'))
            p.drawText(self.rect().translated(0, 42), Qt.AlignCenter, 'WAV   /   MP3   /   FLAC   /   M4A   /   OGG   /   AAC')
            return
        if not self.cache or self.cache.size()!=self.size():
            self.cache = self.background()
        p.drawPixmap(0, 0, self.cache)
        left, right = (self.pixel(v) for v in self.active)
        p.fillRect(left, self.height()-4, right-left, 4, QColor('#ffb467'))
        a, b = self.pixel(self.a), self.pixel(self.b)
        if a < b:
            p.fillRect(QRectF(a, 25, b-a, self.height()), QColor(109, 151, 255, 82))
            p.setPen(QColor('#94acff'))
            for k in (a, b):
                p.drawLine(k, 25, k, self.height())
        for i, mark in enumerate(self.marks, 1):
            k = self.pixel(mark)
            if 0 <= k <= self.width():
                p.fillRect(k, 25, 2, self.height(), QColor('#ffb467'))
                p.fillRect(k, 25, 32, 19, QColor('#ffb467'))
                p.setPen(QColor('#171b22'))
                p.drawText(k+4, 39, f'{i:02}')
        k = self.pixel(self.pos)
        p.setPen(Qt.white)
        p.setBrush(Qt.white)
        p.drawLine(k, 22, k, self.height())
        p.drawPolygon(QPolygonF([QPointF(k-5, 20), QPointF(k+5, 20), QPointF(k, 28)]))
