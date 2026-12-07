from PyQt6.QtCore import Qt, QTimer, QSize, QRectF
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QLinearGradient, QPainterPath
from PyQt6.QtWidgets import QWidget, QLabel, QSizePolicy

from ..common import PANEL, PURPLE, PURPLE_DIM, TEXT, SPECTRUM_BAR_COUNT, scaled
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

class SpectrumVisualizer(QWidget):
    """Barre dal basso con alone viola che pulsa col volume; progresso in fondo."""
    BAR_COUNT = SPECTRUM_BAR_COUNT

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

