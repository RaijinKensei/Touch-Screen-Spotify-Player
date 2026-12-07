import asyncio
import threading

from PyQt6.QtCore import QObject, pyqtSignal

from ..common import SPECTRUM_BAR_COUNT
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

class AudioLoopback(QObject):
    levels = pyqtSignal(list)
    error = pyqtSignal(str)
    SAMPLE_RATE = 44100
    BLOCK_SIZE = 1024        # aggiornamento ~43 volte al secondo
    WINDOW_SIZE = 2048       # finestra FFT mobile: buona risoluzione sui bassi
    BAR_COUNT = SPECTRUM_BAR_COUNT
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

