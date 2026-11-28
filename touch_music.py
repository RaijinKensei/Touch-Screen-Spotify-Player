
import os
import sys
import json
import time
import base64
import hashlib
import secrets
import asyncio
import threading
import ctypes
import webbrowser
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QObject, QEvent, QSize, QRectF, pyqtSignal
from PyQt6.QtGui import (
    QPixmap, QIcon, QColor, QFontMetrics, QPainter, QPen, QLinearGradient, QPainterPath,
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QSizePolicy, QPushButton, QStackedWidget, QToolButton,
    QHBoxLayout, QVBoxLayout, QGridLayout, QScrollArea, QScroller,
)

# -------style-------------------------------------------------------------#

BG = "#0b0b0e"
PANEL = "#141418"
PURPLE = "#8a5cf6"
PURPLE_DIM = "#4b3a7a"
TEXT = "#d9d4ee"
FONT = "Consolas"

def scaled(value, factor):
    return max(1, round(value * factor))


def style_for_scale(scale):
    px = lambda value: scaled(value, scale)
    return f"""
QWidget {{ background: {BG}; color: {TEXT}; font-family: {FONT}; font-size: {px(16)}px; }}
QLabel#panel {{ background: {PANEL}; border-radius: {px(10)}px; }}
QLabel#head {{ color: {TEXT}; font-size: {px(16)}px; }}
QLabel#accent {{ color: {PURPLE}; }}
QLabel#status {{ color: {PURPLE_DIM}; font-size: {px(14)}px; }}
QLabel#title {{ color: {PURPLE}; font-size: {px(26)}px; font-weight: bold; }}
QLabel#artist {{ color: {TEXT}; font-size: {px(18)}px; }}
QLabel#time {{ color: {PURPLE_DIM}; font-size: {px(14)}px; }}
QPushButton {{
    background: {PANEL}; color: {PURPLE}; border: {px(2)}px solid {PURPLE_DIM};
    border-radius: {px(12)}px; font-size: {px(24)}px;
    min-width: {px(56)}px; min-height: {px(56)}px;
}}
QPushButton:pressed {{ background: {PURPLE_DIM}; }}
QPushButton#big {{
    min-width: {px(72)}px; min-height: {px(72)}px; font-size: {px(32)}px;
    border-color: {PURPLE};
}}
QPushButton#small {{ min-width: {px(48)}px; min-height: {px(48)}px; font-size: {px(20)}px; }}
QToolButton {{
    background: {PANEL}; color: {TEXT}; border: {px(2)}px solid {PURPLE_DIM};
    border-radius: {px(12)}px; font-size: {px(14)}px; padding: {px(4)}px;
}}
QToolButton:pressed {{ background: {PURPLE_DIM}; }}
QScrollArea {{ border: none; }}
"""

# ------------------------------------------------------- tasti multimediali --- #
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_NEXT, VK_PREV, VK_PLAY_PAUSE = 0xB0, 0xB1, 0xB3


def press_key(vk: int):
    """Invia un tasto multimediale (non ruba il focus alla finestra attiva)."""
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYUP


# ------------------------------------------- lettura sessione multimediale --- #
class MediaPoller(QObject):
    """Legge brano, copertina e posizione dalla sessione multimediale di Windows."""
    updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._last_key = None
        threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True).start()

    async def _main(self):
        try:
            from winsdk.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
            )
        except Exception as e:  # winsdk non installato
            self.updated.emit({"error": f"winsdk mancante: {e}"})
            return
        manager = await Manager.request_async()
        while True:
            try:
                info = await self._fetch(manager)
            except Exception as e:
                info = {"error": str(e)}
            self.updated.emit(info)
            await asyncio.sleep(1)

    async def _fetch(self, manager):
        session = None
        for s in manager.get_sessions():
            if "spotify" in s.source_app_user_model_id.lower():
                session = s
                break
        if session is None:
            session = manager.get_current_session()
        if session is None:
            return {"none": True}

        props = await session.try_get_media_properties_async()
        timeline = session.get_timeline_properties()
        playback = session.get_playback_info()

        title = props.title or ""
        artist = props.artist or ""          # a volte arriva vuoto
        info = {
            "title": title,
            "artist": artist,
            "playing": int(playback.playback_status) == 4,   # 4 = PLAYING
            "pos": timeline.position.total_seconds(),
            "dur": timeline.end_time.total_seconds(),
        }

        key = (title, artist)
        if key != self._last_key:                 # copertina solo se cambia il brano
            self._last_key = key
            info["cover"] = await self._read_cover(props)
            info["cover_changed"] = True
        return info

    @staticmethod
    async def _read_cover(props):
        try:
            from winsdk.windows.storage.streams import Buffer, DataReader, InputStreamOptions
            ref = props.thumbnail
            if ref is None:
                return None
            stream = await ref.open_read_async()
            size = stream.size
            buf = Buffer(size)
            await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
            reader = DataReader.from_buffer(buf)
            data = bytearray(buf.length)
            reader.read_bytes(data)
            return bytes(data)
        except Exception:
            return None


# ------------------------------------------------------- Spotify Web API ---
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
TOKEN_PATH = BASE_DIR / ".spotify_token.json"
REDIRECT_PORT = 8888
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
SCOPES = ("playlist-read-private playlist-read-collaborative "
          "user-modify-playback-state user-read-playback-state")


def tint_icon(icon, color, size=128):
    """Colora l'icona (mantiene la trasparenza): così vanno bene anche icone nere."""
    pm = icon.pixmap(QSize(size, size))
    if pm.isNull():
        return icon
    out = QPixmap(pm.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.drawPixmap(0, 0, pm)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(out.rect(), QColor(color))
    painter.end()
    return QIcon(out)


def custom_icon(key):
    try:
        config = json.loads(CONFIG_PATH.read_text("utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return QIcon()
    icons = config.get("icons", {}) if isinstance(config, dict) else {}
    path = icons.get(key) if isinstance(icons, dict) else None
    if not path:
        return QIcon()
    path = Path(path)
    if not path.is_absolute():
        path = BASE_DIR / path
    icon = QIcon(str(path))
    if icon.isNull():
        print(f"Icona '{key}' non trovata o non valida: {path}", file=sys.stderr)
        return icon
    # "icon_color" in config.json: colore esadecimale, oppure "original" per non colorare
    color = config.get("icon_color", PURPLE)
    if color and str(color).lower() != "original":
        icon = tint_icon(icon, color)
    return icon


class SpotifyError(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"{code} {message}".strip())
        self.code = code


class Spotify:
    def __init__(self):
        if not CONFIG_PATH.exists():
            CONFIG_PATH.write_text(
                json.dumps({"client_id": "", "screen_index": None}, indent=2),
                "utf-8")
        try:
            self.client_id = json.loads(CONFIG_PATH.read_text("utf-8")).get("client_id", "").strip()
        except Exception:
            self.client_id = ""
        try:
            self.tokens = json.loads(TOKEN_PATH.read_text("utf-8"))
        except Exception:
            self.tokens = {}
        self._playlist_names = {}
        self._rate_limit_until = 0.0
        self._rate_limit_lock = threading.Lock()

    def reload_config(self):
        """Rilegge config.json, così il Client ID si può incollare senza riavviare."""
        try:
            self.client_id = json.loads(CONFIG_PATH.read_text("utf-8-sig")).get("client_id", "").strip()
        except Exception:
            self.client_id = ""

    # --- autenticazione (Authorization Code + PKCE, senza client secret) ---
    def has_token(self):
        return bool(self.tokens.get("refresh_token"))

    def _save(self):
        TOKEN_PATH.write_text(json.dumps(self.tokens), "utf-8")

    def _token_request(self, form: dict):
        data = urllib.parse.urlencode(form).encode()
        req = urllib.request.Request(
            "https://accounts.spotify.com/api/token", data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=15) as r:
            tok = json.loads(r.read())
        tok.setdefault("refresh_token", self.tokens.get("refresh_token"))
        tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 30
        self.tokens = tok
        self._save()

    def authorize(self):
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(8)
        url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code",
            "redirect_uri": REDIRECT_URI, "scope": SCOPES,
            "code_challenge_method": "S256", "code_challenge": challenge,
            "state": state,
        })
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if "code" in q or "error" in q:
                    result.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<html><body>Login completato. "
                                 "Puoi chiudere questa scheda.</body></html>".encode())

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
        server.timeout = 5
        webbrowser.open(url)
        deadline = time.time() + 180
        while not result and time.time() < deadline:
            server.handle_request()
        server.server_close()
        if "code" not in result or result.get("state") != state:
            raise SpotifyError("login", result.get("error", "login non completato"))
        self._token_request({
            "grant_type": "authorization_code", "code": result["code"],
            "redirect_uri": REDIRECT_URI, "client_id": self.client_id,
            "code_verifier": verifier,
        })

    def ensure_token(self):
        if not self.has_token():
            self.authorize()
        elif time.time() >= self.tokens.get("expires_at", 0):
            try:
                self._token_request({
                    "grant_type": "refresh_token",
                    "refresh_token": self.tokens["refresh_token"],
                    "client_id": self.client_id,
                })
            except Exception:
                self.authorize()

    # --- chiamate API ---
    def api(self, method, path, params=None, body=None, retry=True):
        self.ensure_token()
        with self._rate_limit_lock:
            wait = self._rate_limit_until - time.monotonic()
        if wait > 0:
            raise SpotifyError(
                429, f"Limite Spotify: attendi {max(1, int(wait))} secondi e riprova.")
        url = "https://api.spotify.com/v1" + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self.tokens["access_token"],
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry:
                self.tokens["expires_at"] = 0
                return self.api(method, path, params, body, retry=False)
            detail = ""
            try:
                detail = json.loads(e.read()).get("error", {}).get("message", "")
            except Exception:
                pass
            if e.code == 429:
                try:
                    retry_after = max(1, int(float(e.headers.get("Retry-After", "30"))))
                except (TypeError, ValueError):
                    retry_after = 30
                with self._rate_limit_lock:
                    self._rate_limit_until = max(
                        self._rate_limit_until, time.monotonic() + retry_after)
                detail = (
                    f"{detail}. Attendi {retry_after} secondi prima di riprovare."
                    if detail else
                    f"Limite di richieste superato. Attendi {retry_after} secondi.")
            raise SpotifyError(e.code, detail) from e

    def playlists(self):
        out, offset = [], 0
        while True:
            page = self.api("GET", "/me/playlists", params={"limit": 50, "offset": offset})
            for it in page.get("items", []):
                if not it:
                    continue
                imgs = it.get("images") or []
                img = None
                if imgs:  # immagine più vicina a ~300 px
                    img = min(imgs, key=lambda i: abs((i.get("width") or 300) - 300)).get("url")
                out.append({"name": it.get("name") or "Senza nome",
                            "uri": it["uri"], "image": img})
            if not page.get("next"):
                break
            offset += 50
        self._playlist_names = {item["uri"]: item["name"] for item in out}
        return out

    def play_playlist(self, uri):
        body = {"context_uri": uri}
        try:
            self.api("PUT", "/me/player/play", body=body)
            return
        except SpotifyError as e:
            if e.code != 404:     # 404 = nessun dispositivo attivo
                raise
        devices = self.api("GET", "/me/player/devices").get("devices", [])
        pc = next((d for d in devices if d.get("type") == "Computer"),
                  devices[0] if devices else None)
        if not pc:
            raise SpotifyError(404, "nessun dispositivo Spotify attivo")
        self.api("PUT", "/me/player/play", params={"device_id": pc["id"]}, body=body)

    def current_playlist_name(self):
        state = self.api("GET", "/me/player")
        context = state.get("context") or {}
        uri = context.get("uri") or ""
        return self._playlist_names.get(uri, "")


class SpotifyWorker(QObject):
    status = pyqtSignal(str)
    loaded = pyqtSignal(list)
    cover = pyqtSignal(int, bytes)
    playlist_name = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.sp = Spotify()
        self._busy = False

    def load(self):
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        try:
            self.sp.reload_config()
            if not self.sp.client_id:
                self.status.emit(
                    "Manca il Client ID. Crea un'app su developer.spotify.com/dashboard "
                    f"(Redirect URI: {REDIRECT_URI}) e incolla il Client ID in config.json, "
                    "poi tocca ↻.")
                return
            if not self.sp.has_token():
                self.status.emit("Login Spotify: completa l'accesso nel browser sul PC...")
            items = self.sp.playlists()
            self.loaded.emit(items)
            self.status.emit(f"{len(items)} playlist")
            for i, it in enumerate(items):
                if it["image"]:
                    try:
                        with urllib.request.urlopen(it["image"], timeout=15) as r:
                            self.cover.emit(i, r.read())
                    except Exception:
                        pass
        except Exception as e:
            self.status.emit(f"Errore: {e}")
        finally:
            self._busy = False

    def play(self, name, uri):
        def run():
            try:
                self.sp.play_playlist(uri)
                self.playlist_name.emit(name)
                self.status.emit(f"In riproduzione: {name}")
            except Exception as e:
                try:  # ripiego: apre la playlist nell'app desktop
                    os.startfile(uri)
                    self.playlist_name.emit(name)
                    self.status.emit(f"Aperta {name} (premi play) - API: {e}")
                except Exception:
                    self.status.emit(f"Errore: {e}")
        threading.Thread(target=run, daemon=True).start()

    def poll_playlist_name(self):
        def run():
            try:
                name = self.sp.current_playlist_name()
                self.playlist_name.emit(name)
            except Exception as e:
                self.status.emit(f"Errore aggiornamento playlist: {e}")
        threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- widget ---
class ElidedLabel(QLabel):
    """Label che tronca il testo con ... invece di allargarsi."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._full = ""
        self.setMinimumWidth(10)

    def setFullText(self, text):
        self._full = text
        self._elide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        fm = QFontMetrics(self.font())
        self.setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(self.width(), 10)))


def fmt(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02d}"


class SpectrumVisualizer(QWidget):
    """Barre dal basso con alone viola che pulsa col volume; progresso in fondo."""
    BAR_COUNT = 64

    def __init__(self, scale=1.0):
        super().__init__()
        self.scale = scale
        self._progress = 0.0
        self._playing = False
        self._error = ""
        self._energy = 0.0
        self._levels = [0.0] * self.BAR_COUNT
        self._targets = [0.0] * self.BAR_COUNT
        self.setMinimumHeight(scaled(40, scale))
        self.setMaximumHeight(scaled(130, scale))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._animate)
        self._timer.start(25)

    def set_levels(self, levels):
        if not self._playing or len(levels) != self.BAR_COUNT:
            return
        self._targets = [max(0.0, min(1.0, float(level))) for level in levels]

    def set_progress(self, progress):
        self._progress = max(0.0, min(1.0, progress))
        self.update()

    def set_playing(self, playing):
        self._playing = playing
        if not playing:
            self._targets = [0.0] * self.BAR_COUNT

    def set_error(self, message):
        self._error = message
        self.update()

    def _animate(self):
        changed = False
        for i, target in enumerate(self._targets):
            current = self._levels[i]
            smoothing = 0.65 if target > current else 0.18   # sale in fretta, scende morbido
            updated = current + (target - current) * smoothing
            if abs(updated - current) > 0.001:
                self._levels[i] = updated
                changed = True
        target_energy = sum(self._targets) / self.BAR_COUNT
        energy = self._energy + (target_energy - self._energy) * 0.12
        if abs(energy - self._energy) > 0.001:
            self._energy = energy
            changed = True
        if changed:
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(PANEL))
        if self._error:
            painter.setPen(QColor(PURPLE_DIM))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter,
                "Visualizzatore audio non disponibile: installa soundcard e numpy")
            return

        width, height = self.width(), self.height()
        strip = scaled(4, self.scale)                 # striscia del progresso
        base = height - strip - scaled(3, self.scale) # linea di base delle barre

        # alone viola dietro le barre: più intenso quando la musica è forte
        glow = QLinearGradient(0, base, 0, 0)
        c_low = QColor(PURPLE)
        c_low.setAlpha(int(35 + 110 * min(1.0, self._energy * 1.6)))
        c_mid = QColor(PURPLE)
        c_mid.setAlpha(int(8 + 40 * min(1.0, self._energy * 1.6)))
        c_top = QColor(PURPLE)
        c_top.setAlpha(0)
        glow.setColorAt(0.0, c_low)
        glow.setColorAt(0.6, c_mid)
        glow.setColorAt(1.0, c_top)
        painter.fillRect(0, 0, width, base, glow)

        # barre ancorate in basso
        gap = scaled(3, self.scale)
        bar_width = max(1.0, (width - gap * (self.BAR_COUNT - 1)) / self.BAR_COUNT)
        radius = min(bar_width / 2, scaled(2, self.scale))
        min_h = scaled(3, self.scale)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(PURPLE))
        for i, level in enumerate(self._levels):
            bar_height = max(min_h, level * base * 0.96)
            painter.drawRoundedRect(
                QRectF(i * (bar_width + gap), base - bar_height, bar_width, bar_height),
                radius, radius)

        # progresso del brano
        track = QColor(PURPLE_DIM)
        track.setAlpha(140)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0, height - strip, width, strip), strip / 2, strip / 2)
        if self._progress > 0:
            painter.setBrush(QColor(TEXT))
            painter.drawRoundedRect(
                QRectF(0, height - strip, self._progress * width, strip), strip / 2, strip / 2)


class AudioLoopback(QObject):
    levels = pyqtSignal(list)
    error = pyqtSignal(str)
    SAMPLE_RATE = 44100
    BLOCK_SIZE = 1024        # aggiornamento ~43 volte al secondo
    WINDOW_SIZE = 2048       # finestra FFT mobile: buona risoluzione sui bassi
    BAR_COUNT = SpectrumVisualizer.BAR_COUNT
    MIN_FREQ = 45
    MAX_FREQ = 16000
    # Sensibilità: abbassa DB_FLOOR (es. -80) per far reagire anche i suoni deboli,
    # alzalo (es. -65) per ignorare di più il rumore di fondo.
    DB_FLOOR = -74.0
    DB_CEIL = -14.0

    def __init__(self):
        super().__init__()
        self._stop = threading.Event()
        self._playing = threading.Event()
        self._thread = None
        self._agc = 0.0

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._capture, daemon=True)
            self._thread.start()

    def set_playing(self, playing):
        if playing:
            self._playing.set()
        else:
            self._playing.clear()

    def stop(self):
        self._stop.set()
        self._playing.set()
        if self._thread is not None:
            self._thread.join(timeout=1)

    @classmethod
    def spectrum_levels(cls, samples, np):
        audio = np.asarray(samples, dtype=float)
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if audio.size < 8:
            return [0.0] * cls.BAR_COUNT
        audio = audio - audio.mean()
        window = np.hanning(audio.size)
        spectrum = np.abs(np.fft.rfft(audio * window)) * 2.0 / max(float(window.sum()), 1e-12)
        frequencies = np.fft.rfftfreq(audio.size, d=1.0 / cls.SAMPLE_RATE)
        edges = np.geomspace(cls.MIN_FREQ, cls.MAX_FREQ, cls.BAR_COUNT + 1)
        values = np.empty(cls.BAR_COUNT)
        for i, (low, high) in enumerate(zip(edges[:-1], edges[1:])):
            first = int(np.searchsorted(frequencies, low))
            last = int(np.searchsorted(frequencies, high))
            if last > first:
                values[i] = spectrum[first:last].max()
            else:   # banda più stretta di un bin FFT: interpola
                values[i] = np.interp(np.sqrt(low * high), frequencies, spectrum)
        # compensa il calo naturale degli acuti (~3 dB per ottava) per un profilo più uniforme
        centers = np.sqrt(edges[:-1] * edges[1:])
        values = values * np.sqrt(centers / 1000.0)
        db = 20.0 * np.log10(values + 1e-6)
        levels = np.clip((db - cls.DB_FLOOR) / (cls.DB_CEIL - cls.DB_FLOOR), 0.0, 1.0)
        smooth = np.convolve(levels, np.array([0.25, 0.5, 0.25]), mode="same")
        return np.clip(smooth, 0.0, 1.0).tolist()

    def _apply_gain(self, levels, np):
        """Guadagno automatico: amplifica i brani con volume basso, mai in attenuazione."""
        arr = np.asarray(levels, dtype=float)
        self._agc = max(float(arr.max()), self._agc * 0.995)
        gain = min(2.0, max(1.0, 0.9 / max(self._agc, 0.2)))
        return np.clip(arr * gain, 0.0, 1.0).tolist()

    def _capture(self):
        try:
            import numpy as np
            import soundcard as sc
        except ImportError as e:
            self.error.emit(f"Installa le dipendenze audio: python -m pip install soundcard numpy ({e})")
            return

        while not self._stop.is_set():
            if not self._playing.wait(0.1) or self._stop.is_set():
                continue
            try:
                speaker = sc.default_speaker()
                if speaker is None:
                    raise RuntimeError("nessun dispositivo di uscita audio predefinito")
                loopback = sc.get_microphone(
                    id=str(speaker.name), include_loopback=True)
                window = np.zeros(self.WINDOW_SIZE)
                with loopback.recorder(
                        samplerate=self.SAMPLE_RATE, blocksize=self.BLOCK_SIZE) as recorder:
                    while self._playing.is_set() and not self._stop.is_set():
                        samples = recorder.record(numframes=self.BLOCK_SIZE)
                        mono = samples.mean(axis=1) if samples.ndim > 1 else samples
                        window = np.concatenate((window[len(mono):], mono))
                        levels = self.spectrum_levels(window, np)
                        self.levels.emit(self._apply_gain(levels, np))
            except Exception as e:
                if not self._stop.is_set():
                    self.error.emit(f"Loopback audio non disponibile: {e}")
                return


def screen_pixel_size(screen):
    ratio = screen.devicePixelRatio()
    size = screen.size()
    return round(size.width() * ratio), round(size.height() * ratio)


def screen_with_resolution(screens, width, height):
    return next((
        screen for screen in screens
        if abs(screen_pixel_size(screen)[0] - width) <= 4
        and abs(screen_pixel_size(screen)[1] - height) <= 4
    ), None)


def select_screen(screens, screen_index=None):
    if screen_index is not None:
        if type(screen_index) is not int or not 0 <= screen_index < len(screens):
            raise ValueError(
                f"screen_index non valido: {screen_index}. "
                f"Indica un valore tra 0 e {len(screens) - 1}.")
        return screens[screen_index]
    target = screen_with_resolution(screens, 1024, 600)
    if target is None:
        target = screen_with_resolution(screens, 1920, 1080)
    return target if target is not None else screens[0]


class CoverWidget(QWidget):
    """Copertina quadrata che si adatta allo spazio disponibile (non può far crescere la finestra)."""

    def __init__(self, radius=10):
        super().__init__()
        self._pm = None
        self._radius = radius
        self._cache = (0, None)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(300, 300)

    def setPixmap(self, pm):
        self._pm = pm if (pm is not None and not pm.isNull()) else None
        self._cache = (0, None)
        self.update()

    def paintEvent(self, event):
        side = min(self.width(), self.height())
        if side <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(0, (self.height() - side) / 2, side, side)
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)
        painter.fillRect(rect, QColor(PANEL))
        if self._pm is not None:
            if self._cache[0] != side:
                self._cache = (side, self._pm.scaled(
                    int(side), int(side), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
            scaled_pm = self._cache[1]
            painter.drawPixmap(
                int(rect.x() + (side - scaled_pm.width()) / 2),
                int(rect.y() + (side - scaled_pm.height()) / 2), scaled_pm)
        else:
            painter.setPen(QColor(PURPLE_DIM))
            font = painter.font()
            font.setPixelSize(max(12, int(side / 4)))
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "♪")


class MusicPage(QWidget):
    def __init__(self, scale=1.0, large_layout=False, screen_height=600):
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
        self.audio_loopback = AudioLoopback()
        self.audio_loopback.levels.connect(self.bar.set_levels)
        self.audio_loopback.error.connect(self.bar.set_error)
        self.audio_loopback.start()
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
        self.btn_prev.clicked.connect(lambda: press_key(VK_PREV))
        self.btn_play.clicked.connect(lambda: press_key(VK_PLAY_PAUSE))
        self.btn_next.clicked.connect(lambda: press_key(VK_NEXT))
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
        for b, key, fallback, vk in (
            (vol_down, "volume_down", "🔉", VK_VOLUME_DOWN),
            (vol_mute, "volume_mute", "🔇", VK_VOLUME_MUTE),
            (vol_up, "volume_up", "🔊", VK_VOLUME_UP),
        ):
            b.setObjectName("small")
            self._set_control_icon(b, key, fallback, scaled(24, scale))
            b.clicked.connect(lambda _, v=vk: press_key(v))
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

    def stop_audio(self):
        self.audio_loopback.stop()


class PlaylistsPage(QWidget):
    played = pyqtSignal()
    COLS = 5
    ICON = 112
    TILE_W = 172
    TILE_H = 160

    def __init__(self, worker: SpotifyWorker, scale=1.0):
        super().__init__()
        self.worker = worker
        self.scale = scale
        self.icon = scaled(self.ICON, scale)
        self.buttons = []

        head = QLabel("> /Playlist")
        head.setObjectName("head")
        refresh = QPushButton("↻")
        refresh.setObjectName("small")
        refresh.clicked.connect(worker.load)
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

        worker.status.connect(self.status.setText)
        worker.loaded.connect(self.on_loaded)
        worker.cover.connect(self.on_cover)

    @staticmethod
    def _short(name, n=16):
        return name if len(name) <= n else name[:n - 1] + "…"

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
        self.worker.play(name, uri)
        self.played.emit()


class Main(QWidget):
    def __init__(self, scale=1.0, large_layout=False, screen_height=600):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(style_for_scale(scale))

        self.worker = SpotifyWorker()
        self.stack = QStackedWidget()
        self.music = MusicPage(scale, large_layout, screen_height)
        self.playlists = PlaylistsPage(self.worker, scale)
        self.stack.addWidget(self.music)
        self.stack.addWidget(self.playlists)
        self.playlists.played.connect(lambda: self.go_to(0))

        prev_b = QPushButton("◀")
        next_b = QPushButton("▶")
        close_b = QPushButton("✕")
        for b in (prev_b, next_b, close_b):
            b.setObjectName("small")
        prev_b.clicked.connect(lambda: self.go(-1))
        next_b.clicked.connect(lambda: self.go(1))
        close_b.clicked.connect(QApplication.quit)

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

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(1000)
        self.update_clock()

        self.poller = MediaPoller()
        self.poller.updated.connect(self.music.on_media)
        self.worker.playlist_name.connect(self.music.set_playlist_name)
        self.playlist_timer = QTimer(self)
        self.playlist_timer.timeout.connect(self.worker.poll_playlist_name)
        self.playlist_timer.start(60000)
        QTimer.singleShot(500, self.worker.load)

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
                self.go(1 if d.x() < 0 else -1)
        return False

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            QApplication.quit()


def main():
    app = QApplication(sys.argv)
    screens = app.screens()
    try:
        config = json.loads(CONFIG_PATH.read_text("utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        config = {}
    if not isinstance(config, dict):
        config = {}
    for index, screen in enumerate(screens):
        width, height = screen_pixel_size(screen)
        primary = " (principale)" if screen == app.primaryScreen() else ""
        print(f"Schermo {index}: {screen.name()} ({width}x{height} px){primary}")
    target = select_screen(screens, config.get("screen_index"))
    scale = min(target.size().width() / 1024, target.size().height() / 600)
    physical_width, physical_height = screen_pixel_size(target)
    large_layout = physical_width >= 1600 and physical_height >= 900
    print(
        f"Schermo selezionato: {target.name()} "
        f"({physical_width}x{physical_height} px)")
    w = Main(scale, large_layout, target.size().height())
    app.aboutToQuit.connect(w.music.stop_audio)
    w.setFixedSize(target.size())
    w.setGeometry(target.geometry())
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
