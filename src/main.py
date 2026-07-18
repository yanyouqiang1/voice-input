"""主入口：键盘监听 + 录音 + 流式 ASR + 托盘 集成。"""
from __future__ import annotations
import sys
import time
import threading
import signal
from typing import Optional

from pynput import keyboard as pkb  # type: ignore

from audio_capture import AudioStream
from asr_engine import StreamingASR
from typer import type_text, set_last_result, copy_last_to_clipboard
from tray import TrayController
from overlay import OverlayPanel
from config import TRIGGER_KEY_PRIMARY, TRIGGER_KEY_FALLBACKS, PUNC_MODEL
from log_util import get_logger

log = get_logger("main")


def _key_name(k) -> str:
    """把 pynput 的 Key/KeyCode 转成可读名字。"""
    try:
        if isinstance(k, pkb.Key):
            return str(k.name) if hasattr(k, "name") else str(k)
        if isinstance(k, pkb.KeyCode):
            return k.char or f"vk{k.vk}"
    except Exception:
        return repr(k)
    return repr(k)


class VoiceInputApp:
    def __init__(self):
        self._audio = AudioStream()
        self._tray: Optional[TrayController] = None
        self._overlay: Optional[OverlayPanel] = None
        self._asr: Optional[StreamingASR] = None
        self._session_lock = threading.Lock()
        self._session_active = False
        self._session_thread: Optional[threading.Thread] = None
        self._request_session_end = threading.Event()  # 让长会话线程退出
        self._stop_event = threading.Event()
        self._stop_event.set()  # 主循环退出信号
        self._last_partial: str = ""
        # pynput 的边沿检测状态：
        self._edge_lock = threading.Lock()
        self._alt_down = False  # ALT 是否物理按下
        self._listener: Optional[pkb.Listener] = None

    # ---------- 生命周期 ----------
    def start(self):
        # 1. 托盘先起来（如果失败也不致命）
        self._tray = TrayController(
            on_copy_last=self._copy_last,
            on_quit=self.request_stop,
        )
        self._tray.start()

        # 1.5 浮窗起来：常驻右上角，实时显示中间结果
        try:
            self._overlay = OverlayPanel(on_copy_last=self._copy_last)
            self._overlay.start()
            log.debug("overlay panel 已启动")
        except Exception as e:
            log.warning("overlay 启动失败: %s", e)
            self._overlay = None

        # 2. 预热 ASR（首次加载比较慢）
        log.info("正在加载 ASR 模型…")
        if self._tray:
            self._tray.notify("语音输入法", "正在启动，模型加载中…")

        self._asr = StreamingASR(
            on_partial=self._on_partial,
            on_final=self._on_final,
        )
        self._asr.warmup()
        log.info("模型加载完成，可以按住右 ALT 说话了")
        if self._tray:
            self._tray.set_idle()
            self._tray.notify("语音输入法", "启动完成。按住右 ALT 开始听写。")

        # 3. 用 pynput 注册全局键盘监听器（不需要管理员权限）
        self._listener = pkb.Listener(
            on_press=self._on_pynput_press,
            on_release=self._on_pynput_release,
        )
        self._listener.daemon = True
        self._listener.start()
        log.info("监听已启动：按住右 ALT 开始，松开结束")
        log.info("本地标点模型：%s（与 ASR 同源、零网络延迟）", PUNC_MODEL)

        # 4. 主循环
        self._stop_event.clear()
        try:
            # 在 win 上阻塞在主线程等待键盘事件
            while not self._stop_event.is_set():
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def request_stop(self):
        self._stop_event.set()

    def shutdown(self):
        try:
            if self._listener:
                self._listener.stop()
        except Exception:
            pass
        if self._overlay:
            try:
                self._overlay.stop()
            except Exception:
                pass
        if self._tray:
            self._tray.stop()

    # ---------- 用户操作 ----------
    def _copy_last(self):
        text = copy_last_to_clipboard()
        if text:
            if self._tray:
                self._tray.notify("已复制到剪贴板", text[:60])
            if self._overlay:
                self._overlay.notify("copied", f"已复制：{text}")
        else:
            if self._tray:
                self._tray.notify("还没有识别结果", "请先按住右 ALT 说话")
            if self._overlay:
                self._overlay.notify("empty", "还没有识别结果 — 先按住右 Alt 说一句")

    # ---------- 按键事件（pynput 全局监听）----------
    # 只监听"右 Alt"，忽略左 Alt 与通用 alt。
    # Windows 上右 Alt 在 pynput 里通常报作 'alt_gr'（已通过 diag2.py 验证）；
    # 少数键盘会报 'alt_r'，两者都收。其余一律不触发会话。
    RIGHT_ALT_NAMES = {"alt_gr", "alt_r"}

    def _is_right_alt(self, key) -> bool:
        name = (_key_name(key) or "").lower()
        # 严格白名单：必须是 alt_gr 或 alt_r；左 Alt / 通用 alt / Ctrl+Alt / Shift+Alt 全部忽略
        return name in self.RIGHT_ALT_NAMES

    def _on_pynput_press(self, key):
        if not self._is_right_alt(key):
            return
        # 只在第一次按下时触发，避免按住时的 OS repeat 干扰
        with self._edge_lock:
            if self._alt_down:
                return
            self._alt_down = True
        name = _key_name(key)
        log.debug("ALT down (%s)", name)
        if not self._session_active:
            self._session_thread = threading.Thread(target=self._run_session, daemon=True)
            self._session_thread.start()

    def _on_pynput_release(self, key):
        if not self._is_right_alt(key):
            return
        with self._edge_lock:
            if not self._alt_down:
                return
            self._alt_down = False
        name = _key_name(key)
        log.debug("ALT up (%s)", name)
        if self._session_active:
            self._request_session_end.set()

    # ---------- 一次录音会话 ----------
    def _run_session(self):
        """一次"按住到松开"的完整流程，全部在同一个线程里。"""
        with self._session_lock:
            if self._session_active:
                return
            self._session_active = True
            self._request_session_end.clear()

        if self._tray:
            self._tray.set_listening("…")
        if self._overlay:
            self._overlay.set_listening("")
            # 清空 type-on 缓冲
            self._overlay.reset_type_on()
            self._last_partial = ""
        try:
            self._audio.start(
                on_chunk=self._asr.feed if self._asr else None,
                level_callback=None,
            )
            if self._asr:
                self._asr.start_session()
        except Exception as e:
            log.warning("start error: %s", e)
            with self._session_lock:
                self._session_active = False
            if self._tray:
                self._tray.notify("录音启动失败", str(e))
            return

        # 阻塞等到用户松开 ALT
        self._request_session_end.wait()
        log.debug("stop: ALT 释放")

        with self._session_lock:
            self._session_active = False
            try:
                audio = self._audio.stop()
            except Exception as e:
                log.warning("stop audio error: %s", e)
                audio = None
            final = ""
            if self._asr:
                # 等待推理线程返回最终结果（不再依赖 stop 时立刻关流）
                final = self._asr.stop_session() or ""

        if final:
            # final 已经由 Paraformer + punc_model 在本地一次性产出，附带中文标点。
            set_last_result(final)
            if self._tray:
                self._tray.notify(f"识别完成：{final[:40]}", final)
            if self._overlay:
                self._overlay.set_done(final)
            threading.Thread(target=self._do_type, args=(final,), daemon=True).start()
        else:
            if self._tray:
                self._tray.set_idle()
                self._tray.notify("没听到声音", "请确认麦克风权限和输入设备")
            if self._overlay:
                self._overlay.notify("no_sound", "没听到声音，请确认麦克风权限和输入设备")

    def _do_type(self, text: str):
        # 给一个延迟让松开按键事件先回归
        time.sleep(0.08)
        try:
            type_text(text)
        except Exception as e:
            log.warning("type error: %s", e)
            if self._tray:
                self._tray.notify("键入失败", str(e))
            if self._overlay:
                self._overlay.notify("type_fail", f"键入失败：{e}")
        if self._tray:
            self._tray.set_idle()
        # 浮窗的 set_done 自带 1.4s 后回到 idle，这里不强制覆盖    # ---------- ASR 回调（都在 ASR 线程里）----------
    def _on_partial(self, text: str):
        text = text or ""
        # 托盘 tooltip 仍然走全量（用户能看到的最稳的全量）
        if self._tray:
            self._tray.set_listening(text or "…")
        if self._overlay:
            self._push_partial_type_on(text)
        self._last_partial = text

    def _push_partial_type_on(self, new: str):
        """把新 partial 与上次比较：
        - 若 new 是 last 的扩展（追加）→ 直接 append 差额
        - 若 last 是 new 的扩展（回退）→ 把尾部删到 new 长度
        - 否则：保留共同前缀，截断尾部，append 剩余
        """
        if self._overlay is None:
            return
        last = self._last_partial or ""
        new = new or ""
        if new == last:
            return
        # 1. 完全相等
        if not last:
            if new:
                self._overlay.append_text(new)
            return
        # 2. new 是 last 的扩展
        if new.startswith(last):
            self._overlay.append_text(new[len(last):])
            return
        # 3. last 是 new 的扩展 → 回退
        if last.startswith(new):
            self._overlay.backspace_to(len(new))
            return
        # 4. 公共前缀
            # 计算最长公共前缀（字符级，O(n)）
        i = 0
        ml = min(len(last), len(new))
        while i < ml and last[i] == new[i]:
            i += 1
        # 把多余部分删掉，再追加剩余
        if i < len(last):
            self._overlay.backspace_to(i)
        if i < len(new):
            self._overlay.append_text(new[i:])

    def _on_final(self, text: str):
        if self._tray:
            self._tray.set_listening(text or "（识别中…）")
        # 最终结果会在 _run_session 里用 set_done 推到浮窗，这里不再重复


def main():
    app = VoiceInputApp()
    # 处理 Ctrl+C
    signal.signal(signal.SIGINT, lambda *_: app.request_stop())
    app.start()


if __name__ == "__main__":
    main()
