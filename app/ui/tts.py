from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtTextToSpeech import QTextToSpeech

log = logging.getLogger(__name__)


def is_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isascii() for c in letters) / len(letters) > 0.7


class Speaker(QObject):
    finished = Signal()

    def __init__(self, rate: float = 0.0):
        super().__init__()
        self._ko = self._make("ko")
        self._en = self._make("en")
        for e in (self._ko, self._en):
            if e is not None:
                e.setRate(max(-1.0, min(1.0, rate)))
                e.stateChanged.connect(self._on_state)
        self._active = None
        self._speaking = False
        self._guard = QTimer(self)
        self._guard.setSingleShot(True)
        self._guard.timeout.connect(self._done)

    @staticmethod
    def _make(lang: str):
        for engine in ("winrt", "sapi"):
            try:
                if engine not in QTextToSpeech.availableEngines():
                    continue
                t = QTextToSpeech(engine)
                voices = [v for v in t.availableVoices() if v.locale().name().startswith(lang)]
                if not voices:
                    for loc in t.availableLocales():
                        if loc.name().startswith(lang):
                            t.setLocale(loc)
                            voices = [v for v in t.availableVoices() if v.locale().name().startswith(lang)]
                            break
                if voices:
                    t.setVoice(voices[0])
                    return t
            except Exception:  # noqa: BLE001
                log.exception("TTS init failed (%s)", engine)
        return None

    def say(self, text: str):
        eng = self._en if is_english(text) and self._en is not None else self._ko
        self._active = eng
        self._speaking = True
        self._guard.start(int(len(text) * 220 + 4000))
        if eng is None:
            QTimer.singleShot(300, self._done)
            return
        eng.say(text)

    def stop(self):
        """낭독 중단. finished 신호는 보내지 않는다(엔진이 stop 안에서 Ready를 바로 알려도 무시)."""
        self._speaking = False
        self._guard.stop()
        for e in (self._ko, self._en):
            if e is not None and e.state() == QTextToSpeech.State.Speaking:
                try:
                    e.stop()
                except Exception:  # noqa: BLE001
                    log.exception("TTS stop failed")

    def _on_state(self, state):
        if self._speaking and state == QTextToSpeech.State.Ready and self.sender() is self._active:
            self._done()

    def _done(self):
        if not self._speaking:
            return
        self._speaking = False
        self._guard.stop()
        self.finished.emit()
