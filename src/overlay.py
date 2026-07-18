"""浮窗：实时显示中间识别结果 + 最终结果。

行为：
- 启动时不显示；按下 右 Alt → 浮窗从屏幕右下角淡入
- 松开 → DONE_HOLD_MS 毫秒后自动隐藏
- 顶部有"📋 复制上次"按钮

线程模型：所有更新都通过 `_post(...)` 投递到 Tk 主线程。
"""
from __future__ import annotations
import sys
import threading
import time
import tkinter as tk
from typing import Optional, Callable

from log_util import get_logger

log = get_logger("overlay")


# ---------- 颜色 / 尺寸 ----------
BG_CARD    = "#101012"   # 卡片底色
BG_IDLE    = "#1f1f23"
BG_LISTEN  = "#3b0d0d"   # 深红
BG_DONE    = "#0d3b1a"   # 深绿
FG_TEXT    = "#ffffff"
FG_DIM     = "#b8b8b8"
FG_OK      = "#a8ffb8"
BORDER_ID  = "#3a3a3a"
BORDER_LS  = "#ff4d4d"
BORDER_DN  = "#4dff7a"

W, H = 460, 64
CORNER = 12
ALPHA_IDLE = 0.78
ALPHA_BUSY = 0.96
MARGIN_FROM_MOUSE_Y = 80  # 浮窗显示在鼠标上方多少像素
DONE_HOLD_MS = 1200       # done 状态停留多久再隐藏


class OverlayPanel:
    def __init__(self, on_copy_last: Optional[Callable[[], None]] = None):
        self._on_copy_last = on_copy_last
        self._ready = threading.Event()
        self._root: Optional[tk.Tk] = None
        self._frame: Optional[tk.Frame] = None
        self._title_lbl: Optional[tk.Label] = None
        self._body_lbl: Optional[tk.Label] = None
        self._btn_copy: Optional[tk.Button] = None
        self._btn_pin: Optional[tk.Button] = None
        self._state = "idle"
        self._state_lock = threading.Lock()
        self._hide_after: Optional[str] = None
        self._pinned = False  # True = 固定位置（不再跟随鼠标）
        self._typed_count = 0  # 当前显示的字符数（type-on 累加用）
        # 拖动支持
        self._drag_ox = 0
        self._drag_oy = 0
        self._mouse_x = 0
        self._mouse_y = 0

    # ---------- 启动 ----------
    def start(self):
        t = threading.Thread(target=self._run, daemon=True, name="overlay")
        t.start()
        self._ready.wait(timeout=5)

    def _run(self):
        try:
            self._root = tk.Tk()
        except Exception as e:
            log.error("tk init failed: %s", e)
            return
        try:
            self._root.protocol("WM_DELETE_WINDOW", lambda: None)
            self._root.overrideredirect(True)
            self._root.attributes("-topmost", True)
            try:
                self._root.attributes("-alpha", ALPHA_IDLE)
            except Exception:
                pass
            self._root.configure(bg=BG_CARD)

            self._frame = tk.Frame(
                self._root,
                bg=BG_IDLE,
                highlightthickness=2,
                highlightbackground=BORDER_ID,
                highlightcolor=BORDER_ID,
                bd=0,
            )
            self._frame.pack(fill="both", expand=True)

            # 顶部一行：标题 + 复制按钮 + 模式按钮
            top = tk.Frame(self._frame, bg=BG_IDLE)
            top.pack(fill="x", padx=10, pady=(4, 0))

            self._title_lbl = tk.Label(
                top,
                text="🎙️  语音输入法",
                bg=BG_IDLE,
                fg=FG_DIM,
                font=("Microsoft YaHei UI", 10, "bold"),
                anchor="w",
            )
            self._title_lbl.pack(side="left")

            if self._on_copy_last:
                self._btn_copy = tk.Button(
                    top,
                    text="📋 复制上次",
                    command=self._on_copy_last,
                    bg="#222226",
                    fg=FG_TEXT,
                    activebackground="#333338",
                    activeforeground=FG_TEXT,
                    relief="flat",
                    bd=0,
                    font=("Microsoft YaHei UI", 9),
                    padx=8, pady=1,
                    cursor="hand2",
                )
                self._btn_copy.pack(side="right", padx=(6, 0))

            self._body_lbl = tk.Label(
                self._frame,
                text="按住 右 Alt 说话…",
                bg=BG_IDLE,
                fg=FG_DIM,
                font=("Microsoft YaHei UI", 12),
                anchor="w",
                justify="left",
                wraplength=W - 24,
                padx=14, pady=8,
            )
            self._body_lbl.pack(fill="both", expand=True)

            # 初始位置：右下角
            self._root.update_idletasks()
            sw = self._root.winfo_screenwidth()
            sh = self._root.winfo_screenheight()
            self._bottom_right_geometry(sw, sh)
            # 绑定屏幕尺寸变化，重新贴右下
            self._root.bind("<Configure>", self._on_configure)

            # 屏幕外先藏起来
            self._root.geometry(f"{W}x{H}+{-1000}+{-1000}")
            self._root.withdraw()

            # 鼠标跟踪：保留（暂未使用，未来想做"自动"模式可用）
            self._tick_mouse()

            self._ready.set()
            self._root.mainloop()
        except Exception as e:
            log.error("run error: %s", e)

    # ---------- 右下角定位 ----------
    def _bottom_right_geometry(self, sw: int = None, sh: int = None):
        if self._root is None:
            return
        try:
            if sw is None:
                sw = self._root.winfo_screenwidth()
            if sh is None:
                sh = self._root.winfo_screenheight()
            x = sw - W - 24
            y = sh - H - 48  # 任务栏上方留 48px
            self._root.geometry(f"{W}x{H}+{x}+{y}")
        except Exception:
            pass

    def _on_configure(self, e):
        # 只在顶级窗口尺寸变化时响应，避免与内部 widget 冲突
        try:
            if e.widget is self._root:
                self._bottom_right_geometry()
        except Exception:
            pass

    # ---------- 鼠标位置轮询 ----------
    def _tick_mouse(self):
        if self._root is None:
            return
        try:
            self._mouse_x = self._root.winfo_pointerx()
            self._mouse_y = self._root.winfo_pointery()
        except Exception:
            pass
        try:
            self._root.after(60, self._tick_mouse)
        except Exception:
            pass

    # ---------- 投递到 Tk 线程 ----------
    def _post(self, fn):
        if self._root is None:
            return
        try:
            self._root.after(0, fn)
        except Exception:
            pass

    # ---------- 显示 / 隐藏 ----------
    def _cancel_hide(self):
        if self._hide_after and self._root is not None:
            try:
                self._root.after_cancel(self._hide_after)
            except Exception:
                pass
            self._hide_after = None

    # ---------- 公开 API ----------
    def set_listening(self, partial: str = ""):
        def _do():
            self._cancel_hide()
            try:
                self._root.deiconify()
            except Exception:
                pass
            self._apply_state("listening", partial)
        self._post(_do)

    def set_done(self, final: str = ""):
        def _do():
            self._apply_state("done", final)
            self._cancel_hide()
            try:
                self._hide_after = self._root.after(DONE_HOLD_MS, self._hide)
            except Exception:
                pass
        self._post(_do)

    def set_idle(self):
        self._post(self._hide)

    def notify(self, kind: str, text: str = ""):
        """非录音事件提示：弹出显示 1.8s 后隐藏。"""
        def _do():
            try:
                self._root.deiconify()
            except Exception:
                pass
            self._apply_state("hint", text)
            self._cancel_hide()
            try:
                self._hide_after = self._root.after(1800, self._hide)
            except Exception:
                pass
        self._post(_do)

    def _hide(self):
        if self._root is None:
            return
        try:
            self._root.withdraw()
        except Exception:
            pass
        self._apply_state("idle", "")

    # ---------- 状态切换 ----------
    def _short(self, s: str, n: int = 80) -> str:
        s = (s or "").replace("\n", " ").strip()
        return s if len(s) <= n else s[:n - 1] + "…"

    def _apply_state(self, state: str, body: str):
        if self._frame is None or self._title_lbl is None or self._body_lbl is None:
            return
        with self._state_lock:
            self._state = state
            if state == "idle":
                # 清空已显示字符，重置 type-on 计数器
                self._typed_count = 0
        if state == "listening":
            self._frame.configure(bg=BG_LISTEN, highlightbackground=BORDER_LS, highlightcolor=BORDER_LS)
            self._title_lbl.configure(bg=BG_LISTEN, fg="#ffd0d0", text="● 正在听写… (松开 右 Alt 结束)")
            short = self._short(body or "（等待识别…）", 80)
            self._body_lbl.configure(bg=BG_LISTEN, fg=FG_TEXT, text=short)
            try:
                self._root.attributes("-alpha", ALPHA_BUSY)
            except Exception:
                pass
        elif state == "done":
            self._frame.configure(bg=BG_DONE, highlightbackground=BORDER_DN, highlightcolor=BORDER_DN)
            self._title_lbl.configure(bg=BG_DONE, fg=FG_OK, text="✓ 识别完成（已键入光标处）")
            short = self._short(body or "", 80)
            self._body_lbl.configure(bg=BG_DONE, fg=FG_OK, text=short)
            try:
                self._root.attributes("-alpha", ALPHA_BUSY)
            except Exception:
                pass
        elif state == "hint":
            self._frame.configure(bg="#1a2540", highlightbackground="#5e8cff", highlightcolor="#5e8cff")
            self._title_lbl.configure(bg="#1a2540", fg="#cfe1ff", text="提示")
            self._body_lbl.configure(bg="#1a2540", fg=FG_TEXT, text=self._short(body or "", 80))
            try:
                self._root.attributes("-alpha", ALPHA_BUSY)
            except Exception:
                pass
        else:  # idle（虽然隐藏了，保持属性一致）
            self._frame.configure(bg=BG_IDLE, highlightbackground=BORDER_ID, highlightcolor=BORDER_ID)
            self._title_lbl.configure(bg=BG_IDLE, fg=FG_DIM, text="🎙️  语音输入法")
            self._body_lbl.configure(bg=BG_IDLE, fg=FG_DIM, text="按住 右 Alt 说话…")
            try:
                self._root.attributes("-alpha", ALPHA_IDLE)
            except Exception:
                pass

    # ---------- 累加显示 ----------
    def append_chars(self, n: int):
        """在末尾追加 n 个字符（累加式）。"""
        if self._body_lbl is None:
            return
        if n <= 0:
            return
        cur = self._body_lbl.cget("text")
        self._body_lbl.configure(text=cur + ("█" * 0))  # placeholder
        # 真正追加：拿上次 ASR 给的"待追加缓冲"
        buf = getattr(self, "_pending_append", "")
        if buf:
            self._body_lbl.configure(text=cur + buf)
            self._typed_count += len(buf)
            self._pending_append = ""

    def backspace_chars(self, n: int):
        """在末尾删除 n 个字符（ASR 回退时调用）。"""
        if self._body_lbl is None:
            return
        if n <= 0:
            return
        cur = self._body_lbl.cget("text")
        if n >= len(cur):
            self._body_lbl.configure(text="")
            self._typed_count = 0
        else:
            self._body_lbl.configure(text=cur[:-n])
            self._typed_count = max(0, self._typed_count - n)

    def reset_type_on(self):
        """开始新一轮时清空（listening 启动）。"""
        if self._body_lbl is not None:
            self._body_lbl.configure(text="")
        self._typed_count = 0

    def append_text(self, text: str):
        """直接追加一段字符串（用于 type-on 风格的 partial 推送）。"""
        if self._body_lbl is None:
            return
        if not text:
            return
        cur = self._body_lbl.cget("text")
        self._body_lbl.configure(text=cur + text)
        self._typed_count += len(text)

    def backspace_to(self, n_keep: int):
        """回退到只剩 n_keep 个字符。"""
        if self._body_lbl is None:
            return
        cur = self._body_lbl.cget("text")
        if n_keep <= 0:
            self._body_lbl.configure(text="")
            self._typed_count = 0
        elif n_keep < len(cur):
            self._body_lbl.configure(text=cur[:n_keep])
            self._typed_count = n_keep

    def stop(self):
        if self._root is None:
            return
        try:
            self._post(self._root.destroy)
        except Exception:
            pass