import ctypes
import json
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QPixmap, QIcon, QColor, QPainter

BG = "#0b0b0e"
PANEL = "#141418"
PURPLE = "#8a5cf6"
PURPLE_DIM = "#4b3a7a"
TEXT = "#d9d4ee"
FONT = "Consolas"
SPECTRUM_BAR_COUNT = 64
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_NEXT, VK_PREV, VK_PLAY_PAUSE = 0xB0, 0xB1, 0xB3

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
TOKEN_PATH = BASE_DIR / ".spotify_token.json"
REDIRECT_PORT = 8888
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
SCOPES = ("playlist-read-private playlist-read-collaborative "
          "user-modify-playback-state user-read-playback-state")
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

def press_key(vk: int):
    """Invia un tasto multimediale (non ruba il focus alla finestra attiva)."""
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYUP


# ------------------------------------------- lettura sessione multimediale --- #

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

def fmt(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02d}"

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

