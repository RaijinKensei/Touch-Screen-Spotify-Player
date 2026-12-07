import time
from datetime import datetime

from PyQt6.QtCore import Qt, QEvent, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QStackedWidget,
    QHBoxLayout, QVBoxLayout,
)

from ..common import scaled, style_for_scale
from ..models.media import AudioLoopback
from .pages import MusicPage, PlaylistsPage

class MainWindow(QWidget):
    navigation_requested = pyqtSignal(int)
    quit_requested = pyqtSignal()

    def __init__(
            self, audio_loopback: AudioLoopback, scale=1.0,
            large_layout=False):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(style_for_scale(scale))

        self.stack = QStackedWidget()
        self.music = MusicPage(audio_loopback, scale, large_layout)
        self.playlists = PlaylistsPage(scale)
        self.stack.addWidget(self.music)
        self.stack.addWidget(self.playlists)

        prev_b = QPushButton("◀")
        next_b = QPushButton("▶")
        close_b = QPushButton("✕")
        for b in (prev_b, next_b, close_b):
            b.setObjectName("small")
        prev_b.clicked.connect(lambda: self.navigation_requested.emit(-1))
        next_b.clicked.connect(lambda: self.navigation_requested.emit(1))
        close_b.clicked.connect(self.quit_requested.emit)

        self.dots = QLabel()
        self.dots.setObjectName("accent")
        self.dots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock = QLabel()
        self.clock.setObjectName("accent")

        bottom = QHBoxLayout()
        bottom.setContentsMargins(
            scaled(16, scale), 0, scaled(16, scale), scaled(8, scale))
        bottom.addWidget(prev_b)
        bottom.addStretch()
        bottom.addWidget(self.dots)
        bottom.addStretch()
        bottom.addWidget(self.clock)
        bottom.addSpacing(scaled(12, scale))
        bottom.addWidget(next_b)
        bottom.addSpacing(scaled(16, scale))
        bottom.addWidget(close_b)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack, 1)
        lay.addLayout(bottom)
        self.update_dots()
        self.update_clock()

        # swipe: tracciato a livello applicazione
        self._press = None
        QApplication.instance().installEventFilter(self)

    def update_clock(self):
        self.clock.setText(datetime.now().strftime("%H:%M"))

    def go_to(self, n):
        self.stack.setCurrentIndex(n)
        self.update_dots()

    def go(self, d):
        self.go_to((self.stack.currentIndex() + d) % self.stack.count())

    def update_dots(self):
        i = self.stack.currentIndex()
        self.dots.setText("  ".join("●" if k == i else "○" for k in range(self.stack.count())))

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.MouseButtonPress:
            self._press = (ev.globalPosition(), time.time())
        elif t == QEvent.Type.MouseButtonRelease and self._press:
            p0, t0 = self._press
            d = ev.globalPosition() - p0
            self._press = None
            if abs(d.x()) > 140 and abs(d.y()) < 80 and time.time() - t0 < 0.8:
                self.navigation_requested.emit(1 if d.x() < 0 else -1)
        return False

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.quit_requested.emit()

