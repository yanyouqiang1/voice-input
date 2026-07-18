"""流式 ASR 引擎：基于 FunASR Paraformer-streaming。

两种模式：
  • 用 generate() 推进流式：每次送一段 PCM bytes/chunk，返回到目前为止的"已识别"和"中间结果"。
    AutoModel.generate 提供 `is_final` 字段表示当前 chunk 是不是一句话的结尾，
    FunASR streaming 模型会持续产出 `text` (到目前为止说的)。中间结果展现在托盘上。
"""
from __future__ import annotations
import threading
import time
from typing import Callable, Optional

import numpy as np
from funasr import AutoModel

from config import ASR_MODEL, ASR_NGPU, CHUNK_SIZE, FULL_CONTEXT_DECODE, USE_GPU, PUNC_MODEL
from log_util import get_logger

log = get_logger("asr")


class StreamingASR:
    def __init__(self, on_partial: Callable[[str], None], on_final: Callable[[str], None]):
        self._on_partial = on_partial
        self._on_final = on_final
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._chunk_count = 0
        self._running = False
        self._stream_thread: Optional[threading.Thread] = None
        self._final_text = ""
        self._partial_text = ""
        self._model: Optional[AutoModel] = None

    def warmup(self) -> None:
        """模型冷加载一次，录音前调用，避免首次延迟。"""
        if self._model is not None:
            return
        # punc_model="ct-punc" 让 Paraformer 在 final 阶段用本地 CT-Transformer 加中文标点，
        # 不再需要外部 LLM。模型 ~290MB，首次使用自动下载到 ~/.cache/modelscope。
        self._model = AutoModel(
            model=ASR_MODEL,
            punc_model=PUNC_MODEL,
            ngpu=ASR_NGPU,
            disable_update=True,
        )
        log.info("ASR 模型加载完成：%s（device=%s）", ASR_MODEL, _device_summary(self._model))

    def start_session(self) -> None:
        """开始一次录音识别会话。"""
        with self._lock:
            self._chunks.clear()
            self._chunk_count = 0
            self._final_text = ""
            self._partial_text = ""
            self._running = True
            self._stream_thread = threading.Thread(
                target=self._run_inference, daemon=True
            )
            self._stream_thread.start()

    def feed(self, chunk: np.ndarray) -> None:
        """录音线程调用：把刚采到的 PCM 块压入队列。"""
        if not self._running:
            return
        with self._lock:
            self._chunks.append(chunk.copy())
            self._chunk_count += 1

    def stop_session(self) -> str:
        """结束当前会话，阻塞等待识别完成，返回最终文本。"""
        with self._lock:
            if not self._running:
                return ""
            self._running = False
        if self._stream_thread is not None:
            self._stream_thread.join(timeout=30)
            self._stream_thread = None
        return self._final_text

    def _run_inference(self) -> None:
        """在线程里循环：每 200ms 把累积的音频送一次 generate()。"""
        self._last_chunk_idx = 0
        cache: dict = {}
        seen_partial = ""

        # 1. 流式：每个 600ms 推进一次
        while True:
            with self._lock:
                if not self._running:
                    break
                chunks_now = list(self._chunks[self._last_chunk_idx:])
                chunks_consumed = list(self._chunks[: self._last_chunk_idx])
                self._last_chunk_idx = len(self._chunks)
            if not chunks_now:
                # 还没新块
                time.sleep(0.05)
                continue

            audio = np.concatenate(chunks_now).astype(np.int16)
            try:
                res = self._model.generate(
                    input=audio,
                    cache=cache,
                    is_final=False,
                    chunk_size=CHUNK_SIZE,
                )
            except Exception as e:
                # 模型异常跳过本块
                log.warning("infer error: %s", e)
                time.sleep(0.1)
                continue

            text = _extract_text(res)
            if text and text != seen_partial:
                seen_partial = text
                self._partial_text = text
                try:
                    self._on_partial(text)
                except Exception:
                    pass
            time.sleep(0.05)

        # 2. 停止：累积所有音频做"整段"一次识别以拿到最终结果
        with self._lock:
            all_chunks = list(self._chunks)
        if not all_chunks:
            return
        audio = np.concatenate(all_chunks).astype(np.int16)
        try:
            # 用 streaming 模式再跑一次 is_final=True，会触发"尾段"识别
            res_final = self._model.generate(
                input=audio,
                is_final=True,
                chunk_size=CHUNK_SIZE,
            )
            final = _extract_text(res_final) or seen_partial
        except Exception as e:
            log.warning("final infer error: %s", e)
            final = seen_partial

        self._final_text = final
        try:
            self._on_final(final)
        except Exception:
            pass


def _extract_text(result) -> str:
    """FunASR 返回是 list[SentTimestamp]。提取 text 字段。"""
    if not result:
        return ""
    if isinstance(result, list):
        result = result[0]
    if isinstance(result, dict):
        text = result.get("text", "")
    else:
        text = getattr(result, "text", "")
    return (text or "").strip()


def _device_summary(model) -> str:
    """看一下 FunASR 模型底层 provider（onnx） / 设备。

    返回形如：
      type=... onnx=['CUDAExecutionProvider', 'CPUExecutionProvider']
      type=... torch=['cuda:0']
      unknown  （拿不到）
    """
    parts = []
    try:
        inner = getattr(model, "model", model)
        parts.append(f"type={type(inner).__module__}.{type(inner).__name__}")
    except Exception:
        parts.append("type=?")
    # torch 路径：直接看参数 device
    try:
        import torch  # type: ignore
        if isinstance(getattr(model, "model", None), torch.nn.Module):
            devs = sorted({str(p.device) for p in model.model.parameters()})
            parts.append(f"torch={devs}")
    except Exception:
        pass
    # onnxruntime 路径：在 inner 或其子模块里找 session
    try:
        import onnxruntime as ort  # type: ignore
        sess = None
        for owner in (model, getattr(model, "model", None)):
            if owner is None:
                continue
            s = getattr(owner, "session", None) or getattr(owner, "onnx_session", None)
            if isinstance(s, ort.InferenceSession):
                sess = s
                break
            # 也可能在子属性里（递归一层）
            for name in dir(owner):
                if name.startswith("_"):
                    continue
                try:
                    val = getattr(owner, name)
                    if isinstance(val, ort.InferenceSession):
                        sess = val
                        break
                except Exception:
                    continue
            if sess is not None:
                break
        if sess is not None:
            parts.append(f"onnx={sess.get_providers()}")
    except Exception:
        pass
    return " ".join(parts)
