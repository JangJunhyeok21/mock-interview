"""마이크 상시 스트림. 녹음 구간만 wav로 잘라 저장하고 레벨 미터 값을 제공한다."""
from __future__ import annotations

import collections
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf


def list_input_devices() -> list[tuple[int, str]]:
    out = []
    try:
        hostapis = sd.query_hostapis()
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                api = hostapis[d["hostapi"]]["name"]
                if "MME" in api:  # 중복을 줄이기 위해 MME 목록만
                    out.append((i, d["name"]))
    except Exception:  # noqa: BLE001
        pass
    return out


class AudioRecorder:
    def __init__(self, device: int | None = None, samplerate: int = 48000):
        self.device = device
        self.samplerate = samplerate
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._recording = False
        self._chunks: list[np.ndarray] = []
        self._rec_t0 = 0.0
        self._first_block_t = None
        self.level = 0.0  # 0~1
        self._recent = collections.deque(maxlen=50)

    def start(self):
        if self._stream:
            return
        try:
            self._stream = sd.InputStream(device=self.device, channels=1, samplerate=self.samplerate, dtype="float32",
                                          blocksize=0, callback=self._cb)
        except Exception:  # noqa: BLE001
            info = sd.query_devices(self.device, "input")
            self.samplerate = int(info["default_samplerate"])
            self._stream = sd.InputStream(device=self.device, channels=1, samplerate=self.samplerate, dtype="float32",
                                          blocksize=0, callback=self._cb)
        self._stream.start()

    def stop(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def _cb(self, indata, frames, time_info, status):  # noqa: ARG002
        now = time.perf_counter()
        block = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(block ** 2)) + 1e-9)
        self.level = max(0.0, min(1.0, (20 * np.log10(rms) + 60) / 50))
        with self._lock:
            if self._recording:
                block_start = now - frames / self.samplerate
                if self._first_block_t is None:
                    # 녹음 시작 시각 이전 부분은 잘라 영상과 맞춘다
                    skip = int(max(0.0, self._rec_t0 - block_start) * self.samplerate)
                    pad = int(max(0.0, block_start - self._rec_t0) * self.samplerate)
                    if pad:
                        self._chunks.append(np.zeros(pad, dtype=np.float32))
                    block = block[skip:]
                    self._first_block_t = block_start
                self._chunks.append(block)

    def begin(self, t0: float):
        with self._lock:
            self._chunks = []
            self._rec_t0 = t0
            self._first_block_t = None
            self._recording = True

    def end(self, path: str | Path, t1: float) -> float:
        time.sleep(0.05)  # 마지막 블록 수신
        with self._lock:
            self._recording = False
            data = np.concatenate(self._chunks) if self._chunks else np.zeros(1, dtype=np.float32)
            self._chunks = []
        want = int((t1 - self._rec_t0) * self.samplerate)
        if want > 0:
            data = data[:want] if len(data) >= want else np.concatenate([data, np.zeros(want - len(data), np.float32)])
        sf.write(str(path), data, self.samplerate, subtype="PCM_16")
        return len(data) / self.samplerate
