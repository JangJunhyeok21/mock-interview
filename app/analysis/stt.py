"""faster-whisper 음성 인식. GPU(float16) → 실패 시 CPU(int8) 자동 전환."""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..gpu import register_cuda_dlls
from ..paths import models_dir

log = logging.getLogger(__name__)


@dataclass
class Word:
    start: float
    end: float
    text: str
    prob: float


@dataclass
class Transcript:
    text: str
    language: str
    words: list[Word] = field(default_factory=list)
    segments: list[tuple[float, float, str]] = field(default_factory=list)
    device: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class SpeechRecognizer:
    def __init__(self, prefer_gpu: bool = True, model_name: str | None = None):
        self.prefer_gpu = prefer_gpu
        self.model_name = model_name
        self._model = None
        self.device = ""

    def _candidates(self):
        turbo = models_dir() / "whisper-large-v3-turbo"
        small = models_dir() / "whisper-small"
        if self.model_name:
            p = models_dir() / self.model_name
            yield ("cuda", "float16", p)
            yield ("cpu", "int8", p)
            return
        if self.prefer_gpu:
            yield ("cuda", "float16", turbo)
            yield ("cuda", "int8_float16", turbo)
        yield ("cpu", "int8", small if small.exists() else turbo)

    def load(self):
        if self._model is not None:
            return self._model
        register_cuda_dlls()
        from faster_whisper import WhisperModel
        import numpy as np

        last_err = None
        for device, ctype, path in self._candidates():
            if not path.exists():
                continue
            try:
                m = WhisperModel(str(path), device=device, compute_type=ctype)
                # 실제 커널이 도는지 0.5초 무음으로 확인 (Blackwell 등 미지원 GPU 거르기)
                list(m.transcribe(np.zeros(8000, dtype=np.float32), language="ko")[0])
                self._model = m
                self.device = f"{device}/{ctype}/{path.name}"
                log.info("STT model loaded: %s", self.device)
                return m
            except Exception as e:  # noqa: BLE001
                last_err = e
                log.warning("STT load failed on %s/%s: %s", device, ctype, e)
        raise RuntimeError(f"음성 인식 모델을 불러오지 못했습니다: {last_err}")

    def transcribe(self, wav_path: str | Path, language: str | None = "ko", initial_prompt: str | None = None) -> Transcript:
        from .audio_io import load_mono

        model = self.load()
        audio, _ = load_mono(wav_path, 16000)
        segments, info = model.transcribe(
            audio,
            language=language,
            beam_size=5,
            word_timestamps=True,
            vad_filter=False,  # 쉼·습관어 분석을 위해 원본 그대로
            condition_on_previous_text=False,
            initial_prompt=initial_prompt or "음, 어, 그, 저는 이 질문에 대해 말씀드리겠습니다.",
        )
        words: list[Word] = []
        segs = []
        texts = []
        for s in segments:
            segs.append((float(s.start), float(s.end), s.text.strip()))
            texts.append(s.text.strip())
            for w in s.words or []:
                words.append(Word(float(w.start), float(w.end), w.word.strip(), float(w.probability)))
        return Transcript(" ".join(texts).strip(), info.language, words, segs, self.device)
