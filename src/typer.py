"""键入到当前光标处 + 复制到剪贴板备份。"""
from __future__ import annotations
import threading
import time
from typing import Optional

import pyperclip
from pynput.keyboard import Controller, Key


_typing_lock = threading.Lock()
_keyboard = Controller()
_last_result: Optional[str] = None
_last_lock = threading.Lock()


def get_last_result() -> Optional[str]:
    with _last_lock:
        return _last_result


def set_last_result(text: str) -> None:
    global _last_result
    with _last_lock:
        _last_result = text


def copy_last_to_clipboard() -> Optional[str]:
    text = get_last_result()
    if text:
        pyperclip.copy(text)
    return text


def type_text(text: str, interval: float = 0.0) -> None:
    """把 text 模拟键盘敲到当前焦点处。"""
    if not text:
        return
    with _typing_lock:
        # 用剪贴板 + Ctrl+V 更稳，能保留换行/中文标点
        prev = pyperclip.paste()
        try:
            pyperclip.copy(text)
            time.sleep(0.02)
            with _keyboard.pressed(Key.ctrl):
                _keyboard.press("v")
                _keyboard.release("v")
        finally:
            # 还原剪贴板（给个短暂延迟确保粘贴完成）
            time.sleep(0.05)
            try:
                pyperclip.copy(prev if prev is not None else "")
            except Exception:
                pass
