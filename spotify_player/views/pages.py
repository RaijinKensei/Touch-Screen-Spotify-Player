import time

from PyQt6.QtCore import Qt, QTimer, QSize, pyqtSignal
from PyQt6.QtGui import QPixmap, QIcon, QColor
from PyQt6.QtWidgets import (
    QWidget, QLabel, QPushButton, QToolButton, QHBoxLayout, QVBoxLayout,
    QGridLayout, QScrollArea, QScroller,
)

from ..common import (
    PANEL, custom_icon, scaled, fmt,
)
from ..models.media import AudioLoopback
from .widgets import CoverWidget, ElidedLabel, SpectrumVisualizer
class MusicPage(QWidget):
    previous_requested = pyqtSignal()
    play_pause_requested = pyqtSignal()
    next_requested = pyqtSignal()
    volume_requested = pyqtSignal(str)

    def __init__(
            self, audio_loopback: AudioLoopback, scale=1.0,
            large_layout=False):
        super().__init__()
        self.scale = scale
        self.pos = 0.0
        self.dur = 0.0
        self.playing = False
        self.stamp = time.time()

        self.cover = CoverWidget(scaled(10, scale))
        self.cover.setMinimumSize(scaled(80, scale), scaled(80, scale))

        head = QLabel("> /Media")
        self.head = head
        head.setObjectName("head")
        self.title = ElidedLabel("Nessun brano")
        self.title.setObjectName("title")
        self.artist = ElidedLabel("")
        self.artist.setObjectName("artist")

        self.bar = SpectrumVisualizer(scale)
        self.audio_loopback = audio_loopback
        self.audio_loopback.levels.connect(self.bar.set_levels)
        self.audio_loopback.error.connect(self.bar.set_error)
        self.t_pos = QLabel("0:00")
        self.t_pos.setObjectName("time")
        self.t_dur = QLabel("0:00")
        self.t_dur.setObjectName("time")
        times = QHBoxLayout()
        times.addWidget(self.t_pos)
        times.addStretch()
        times.addWidget(self.t_dur)

        self.btn_prev = QPushButton("⏮")
        self.btn_play = QPushButton("▶")
        self.btn_play.setObjectName("big")
        self.btn_next = QPushButton("⏭")
        for button, key, fallback in (
            (self.btn_prev, "previous", "⏮"),
            (self.btn_next, "next", "⏭"),
        ):
            self._set_control_icon(button, key, fallback, scaled(30, scale))
        self._set_play_icon(False)
        self.btn_prev.clicked.connect(self.previous_requested.emit)
        self.btn_play.clicked.connect(self.play_pause_requested.emit)
        self.btn_next.clicked.connect(self.next_requested.emit)
        controls = QHBoxLayout()
        controls.setSpacing(scaled(20, scale))
        controls.addStretch()
        controls.addWidget(self.btn_prev)
        controls.addWidget(self.btn_play)
        controls.addWidget(self.btn_next)
        controls.addStretch()

        vol_down = QPushButton("🔉")
        vol_mute = QPushButton("🔇")
        vol_up = QPushButton("🔊")
        for b, key, fallback, command in (
            (vol_down, "volume_down", "🔉", "volume_down"),
            (vol_mute, "volume_mute", "🔇", "volume_mute"),
            (vol_up, "volume_up", "🔊", "volume_up"),
        ):
            b.setObjectName("small")
            self._set_control_icon(b, key, fallback, scaled(24, scale))
            b.clicked.connect(
                lambda _, action=command: self.volume_requested.emit(action))
        vol = QHBoxLayout()
        vol.setSpacing(scaled(14, scale))
        vol.addStretch()
        vol.addWidget(vol_down)
        vol.addWidget(vol_mute)
        vol.addWidget(vol_up)
        vol.addStretch()

        if large_layout:
            details = QVBoxLayout()
            details.addWidget(head)
            details.addStretch()
            details.addWidget(self.title)
            details.addWidget(self.artist)
            details.addStretch()

            hero = QHBoxLayout()
            hero.setSpacing(scaled(28, scale))
            hero.addWidget(self.cover, 4)
            hero.addLayout(details, 6)

            actions = QHBoxLayout()
            actions.addLayout(controls, 2)
            actions.addLayout(vol)

            root = QVBoxLayout(self)
            margin = scaled(10, scale)
            root.setContentsMargins(margin, margin, margin, margin)
            root.setSpacing(scaled(8, scale))
            root.addLayout(hero, 4)
            root.addWidget(self.bar, 1)
            root.addLayout(times)
            root.addLayout(actions)
        else:
            right = QVBoxLayout()
            right.addWidget(head)
            right.addSpacing(scaled(10, scale))
            right.addWidget(self.title)
            right.addWidget(self.artist)
            right.addStretch(1)
            right.addWidget(self.bar, 1)
            right.addLayout(times)
            right.addSpacing(scaled(10, scale))
            right.addLayout(controls)
            right.addSpacing(scaled(10, scale))
            right.addLayout(vol)

            root = QHBoxLayout(self)
            margin = scaled(16, scale)
            root.setContentsMargins(margin, margin, margin, margin)
            root.setSpacing(scaled(24, scale))
            root.addWidget(self.cover, 4)
            root.addLayout(right, 6)

        self.tick = QTimer(self)
        self.tick.timeout.connect(self._refresh_bar)
        self.tick.start(500)

    def set_playlist_name(self, name):
        self.head.setText(f"> /Media /{name}" if name else "> /Media")

    @staticmethod
    def _set_control_icon(button, key, fallback, size):
        icon = custom_icon(key)
        button.setIcon(icon)
        button.setIconSize(QSize(size, size))
        button.setText("" if not icon.isNull() else fallback)

    def _set_play_icon(self, playing):
        state = "pause" if playing else "play"
        fallback = "⏸" if playing else "▶"
        self._set_control_icon(
            self.btn_play, state, fallback, scaled(38, self.scale))

    def on_media(self, info: dict):
        if info.get("error"):
            self.title.setFullText("Errore lettura media")
            self.artist.setFullText(info["error"])
            return
        if info.get("none"):
            self.title.setFullText("Nessun brano")
            self.artist.setFullText("Apri Spotify e premi play")
            self.playing = False
            self.pos, self.dur, self.stamp = 0.0, 0.0, time.time()
            self.bar.set_playing(False)
            self.audio_loopback.set_playing(False)
            self._set_play_icon(False)
            self._refresh_bar()
            return
        self.title.setFullText(info["title"] or "Sconosciuto")
        self.artist.setFullText(info["artist"] or "Artista non disponibile")
        self.playing = info["playing"]
        self.pos, self.dur, self.stamp = info["pos"], info["dur"], time.time()
        self.bar.set_playing(self.playing)
        self.audio_loopback.set_playing(self.playing)
        self._set_play_icon(self.playing)
        if info.get("cover_changed"):
            data = info.get("cover")
            pm = QPixmap()
            if data and pm.loadFromData(data):
                self.cover.setPixmap(pm)
            else:
                self.cover.setPixmap(None)
        self._refresh_bar()

    def _refresh_bar(self):
        pos = self.pos + (time.time() - self.stamp if self.playing else 0)
        if self.dur > 0:
            pos = min(pos, self.dur)
            self.bar.set_progress(pos / self.dur)
        else:
            self.bar.set_progress(0.0)
        self.t_pos.setText(fmt(pos))
        self.t_dur.setText(fmt(self.dur))

class PlaylistsPage(QWidget):
    played = pyqtSignal()
    load_requested = pyqtSignal()
    play_requested = pyqtSignal(str, str)
    COLS = 5
    ICON = 112
    TILE_W = 172
    TILE_H = 160

    def __init__(self, scale=1.0):
        super().__init__()
        self.scale = scale
        self.icon = scaled(self.ICON, scale)
        self.buttons = []

        head = QLabel("> /Playlist")
        head.setObjectName("head")
        refresh = QPushButton("↻")
        refresh.setObjectName("small")
        refresh.clicked.connect(self.load_requested.emit)
        top = QHBoxLayout()
        top.addWidget(head)
        top.addStretch()
        top.addWidget(refresh)

        self.status = QLabel("Caricamento...")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)

        self.holder = QWidget()
        self.grid = QGridLayout(self.holder)
        self.grid.setSpacing(scaled(12, scale))
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.holder)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # scorrimento verticale col dito
        QScroller.grabGesture(self.scroll.viewport(),
                              QScroller.ScrollerGestureType.LeftMouseButtonGesture)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(
            scaled(24, scale), scaled(16, scale),
            scaled(24, scale), scaled(8, scale))
        lay.addLayout(top)
        lay.addWidget(self.status)
        lay.addWidget(self.scroll, 1)

    @staticmethod
    def _short(name, n=16):
        return name if len(name) <= n else name[:n - 1] + "…"

    def set_status(self, message):
        self.status.setText(message)

    def on_loaded(self, items):
        for b in self.buttons:
            b.deleteLater()
        self.buttons = []
        ph = QPixmap(self.icon, self.icon)
        ph.fill(QColor(PANEL))
        for i, it in enumerate(items):
            b = QToolButton()
            b.setIcon(QIcon(ph))
            b.setIconSize(QSize(self.icon, self.icon))
            b.setText(self._short(it["name"]))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setFixedSize(
                scaled(self.TILE_W, self.scale), scaled(self.TILE_H, self.scale))
            b.clicked.connect(lambda _, n=it["name"], u=it["uri"]: self._play(n, u))
            self.grid.addWidget(b, i // self.COLS, i % self.COLS)
            self.buttons.append(b)

    def on_cover(self, i, data):
        pm = QPixmap()
        if 0 <= i < len(self.buttons) and pm.loadFromData(data):
            self.buttons[i].setIcon(QIcon(pm.scaled(
                self.icon, self.icon, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)))

    def _play(self, name, uri):
        self.status.setText(f"Avvio: {name}...")
        self.play_requested.emit(name, uri)
        self.played.emit()

