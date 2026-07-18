"""托盘：图标 + 菜单 + 通知。

Windows 上 tooltip 是可见的（hover 托盘图标上）
为了让"中间识别结果"对用户实时可见，我们：
 1. 把识别文本写到 tooltip 的 title 字段
 2. 听写中用红/橙图标 + 录音波形提示
"""
from __future__ import annotations
import os
import threading
import sys
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont

from log_util import get_logger

log = get_logger("tray")

try:
    import pystray
    from pystray import MenuItem, Menu
except Exception as e:
    pystray = None
    log.warning("pystray import failed: %s", e)


def _make_default_icon() -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, size - 2, size - 2), fill=(40, 40, 40, 240))
    d.rounded_rectangle((size // 2 - 4, 12, size // 2 + 4, 38),
                        radius=4, fill=(255, 255, 255, 240))
    d.arc((16, 24, size - 16, size - 8), start=20, end=160,
          fill=(255, 255, 255, 240), width=3)
    d.line((size // 2, size // 2 + 6, size // 2, size - 8),
           fill=(255, 255, 255, 240), width=3)
    return img


def _make_listening_icon(level: float = 0.0) -> Image.Image:
    """录音中图标：红色圆底 + 麦克风 + 电平条。"""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # 红色圆底
    d.ellipse((2, 2, size - 2, size - 2), fill=(200, 30, 30, 240))
    # 麦克风头
    d.rounded_rectangle((size // 2 - 5, 10, size // 2 + 5, 36),
                        radius=5, fill=(255, 255, 255, 240))
    # 麦克风脚 + 底座
    d.arc((14, 22, size - 14, size - 6), start=20, end=160,
          fill=(255, 255, 255, 240), width=3)
    d.line((size // 2, size // 2 + 4, size // 2, size - 6),
           fill=(255, 255, 255, 240), width=3)
    # 电平条
    bar_h = max(2, min(20, int(level * 60)))
    d.rectangle((size - 14, size - 8 - bar_h, size - 6, size - 6),
                fill=(255, 255, 255, 240))
    return img


class TrayController:
    def __init__(self, on_copy_last: Callable[[], None], on_quit: Callable[[], None]):
        self.on_copy_last = on_copy_last
        self.on_quit = on_quit
        self._icon = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._state_lock = threading.Lock()
        self._state: str = "idle"
        self._partial: str = ""
        self._level: float = 0.0
        self._icon_idle = _make_default_icon()
        self._icon_active = _make_listening_icon()

    def start(self) -> None:
        if pystray is None:
            log.warning("pystray 不可用，托盘将被跳过")
            return
        t = threading.Thread(target=self._run, daemon=True)
        t.start()
        self._ready.wait(timeout=5)

    def _run(self) -> None:
        try:
            menu = pystray.Menu(
                MenuItem("复制最近一次识别结果", lambda *_: self.on_copy_last()),
                MenuItem("退出", lambda *_: self.on_quit()),
            )
            self._icon = pystray.Icon(
                "voice-input",
                icon=self._icon_idle,
                title="语音输入法：按住 右 ALT 说话",
                menu=menu,
            )
            self._ready.set()
            self._icon.run()
        except Exception as e:
            log.error("run error: %s", e)

    def _short(self, s: str, n: int = 32) -> str:
        s = (s or "").replace("\n", " ").strip()
        return s if len(s) <= n else s[: n - 1] + "…"

    def _update_title(self) -> None:
        if self._icon is None:
            return
        try:
            with self._state_lock:
                state = self._state
                partial = self._partial
                level = self._level
            if state == "idle":
                self._icon.icon = self._icon_idle
                self._icon.title = "语音输入法：按住 右 ALT 说话"
            else:
                self._icon.icon = _make_listening_icon(level)
                short = self._short(partial or "（等待识别…）", 48)
                self._icon.title = f"🎙️ {short}"
        except Exception as e:
            # pystray 在 Win 上某些版本改 icon 后会触发守护；忽略
            pass

    def set_idle(self) -> None:
        with self._state_lock:
            self._state = "idle"
            self._partial = ""
            self._level = 0.0
        self._update_title()

    def set_listening(self, partial: str = "") -> None:
        with self._state_lock:
            self._state = "listening"
            self._partial = partial
        self._update_title()

    def set_level(self, level: float) -> None:
        """麦克风电平，用于在图标上画一个跟随声音的条。"""
        with self._state_lock:
            self._level = float(level)
            # 阈值去抖：电平变化不显著时不必重画
            if hasattr(self, "_last_painted_level") and abs(self._level - self._last_painted_level) < 0.04:
                return
            self._last_painted_level = self._level
        self._update_title()

    def notify(self, title: str, body: str) -> None:
        if self._icon is None:
            return
        try:
            self._icon.notify(title=title, message=body, app_id="VoiceInput")
        except Exception:
            pass

    def stop(self) -> None:
        if self._icon is None:
            return
        try:
            self._icon.stop()
        except Exception:
            pass
