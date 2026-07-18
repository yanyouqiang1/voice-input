"""音频采集：sounddevice 流，chunk 化输出。"""
from __future__ import annotations
import queue
import threading
import numpy as np
import sounddevice as sd
from typing import Optional

from config import SAMPLE_RATE, CHANNELS, DTYPE


class AudioStream:
    """一次录制会话：start -> 推小块音频 -> stop -> 拿到完整 buffer。"""

    def __init__(self, sample_rate: int = SAMPLE_RATE, channels: int = CHANNELS):
        self.sample_rate = sample_rate
        self.channels = channels
        self._stop_flag = threading.Event()
        self._stream: Optional[sd.InputStream] = None
        self._frames: list[np.ndarray] = []
        self._frames_lock = threading.Lock()
        self._on_chunk: Optional[callable] = None
        self._level_callback: Optional[callable] = None

    @property
    def is_active(self) -> bool:
        return self._stream is not None and not self._stop_flag.is_set()

    def start(self, on_chunk=None, level_callback=None) -> None:
        """开始录音。
        on_chunk(audio_chunk) 会在每个采样块（约 60ms）上调用。
        level_callback(rms) 每块触发一次，用于电平显示。
        """
        if self.is_active:
            return
        self._stop_flag.clear()
        self._frames = []
        self._on_chunk = on_chunk
        self._level_callback = level_callback

        blocksize = int(self.sample_rate * 0.06)  # 60ms
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype=DTYPE,
            blocksize=blocksize,
            callback=self._callback,
        )
        self._stream.start()

    def _callback(self, indata, frames, time_, status):
        if status:
            # 输入溢出等信息；忽略不致命
            pass
        # 单声道
        if indata.ndim > 1:
            mono = indata[:, 0]
        else:
            mono = indata
        chunk = mono.copy()
        with self._frames_lock:
            self._frames.append(chunk)
        if self._on_chunk is not None:
            try:
                self._on_chunk(chunk)
            except Exception:
                pass
        if self._level_callback is not None:
            try:
                rms = float(np.sqrt(np.mean(np.square(chunk.astype(np.float32) / 32768.0))))
                self._level_callback(rms)
            except Exception:
                pass

    def stop(self) -> np.ndarray:
        """停止录音并返回完整 int16 buffer（一维）。"""
        if not self.is_active:
            return np.zeros(0, dtype=np.int16)
        self._stop_flag.set()
        try:
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
        finally:
            self._stream = None
        with self._frames_lock:
            if not self._frames:
                return np.zeros(0, dtype=np.int16)
            audio = np.concatenate(self._frames).astype(np.int16)
            self._frames.clear()
        return audio
