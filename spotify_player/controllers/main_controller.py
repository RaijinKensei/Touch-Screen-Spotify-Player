from PyQt6.QtCore import QObject, QTimer

from ..common import (
    VK_NEXT, VK_PLAY_PAUSE, VK_PREV, VK_VOLUME_DOWN, VK_VOLUME_MUTE,
    VK_VOLUME_UP, press_key,
)
from ..models.media import AudioLoopback, MediaPoller
from ..models.spotify import SpotifyWorker
from ..views.main_window import MainWindow


class MainController(QObject):
    VOLUME_KEYS = {
        "volume_down": VK_VOLUME_DOWN,
        "volume_mute": VK_VOLUME_MUTE,
        "volume_up": VK_VOLUME_UP,
    }

    def __init__(self, app, scale=1.0, large_layout=False):
        super().__init__()
        self.app = app
        self.spotify = SpotifyWorker()
        self.audio = AudioLoopback()
        self.window = MainWindow(self.audio, scale, large_layout)
        self.media = MediaPoller()

        self.audio.start()
        self.media.updated.connect(self.window.music.on_media)
        self.spotify.playlist_name.connect(self.window.music.set_playlist_name)
        self.window.music.previous_requested.connect(lambda: press_key(VK_PREV))
        self.window.music.play_pause_requested.connect(
            lambda: press_key(VK_PLAY_PAUSE))
        self.window.music.next_requested.connect(lambda: press_key(VK_NEXT))
        self.window.music.volume_requested.connect(self._set_volume)
        self.window.navigation_requested.connect(self.window.go)
        self.window.quit_requested.connect(self.app.quit)
        self.window.playlists.played.connect(lambda: self.window.go_to(0))
        self.window.playlists.load_requested.connect(self.spotify.load)
        self.window.playlists.play_requested.connect(self.spotify.play)
        self.spotify.status.connect(self.window.playlists.set_status)
        self.spotify.loaded.connect(self.window.playlists.on_loaded)
        self.spotify.cover.connect(self.window.playlists.on_cover)

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.window.update_clock)
        self.clock_timer.start(1000)

        self.playlist_timer = QTimer(self)
        self.playlist_timer.timeout.connect(self.spotify.poll_playlist_name)
        self.playlist_timer.start(60000)

        self.app.aboutToQuit.connect(self.audio.stop)
        QTimer.singleShot(500, self.spotify.load)

    def _set_volume(self, action):
        press_key(self.VOLUME_KEYS[action])
