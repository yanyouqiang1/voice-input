# 语音输入法 (Voice Input)

> 按住 **右 Alt** 键说话 → 松开 → 识别结果自动键入到当前光标处。
> 中间识别结果会实时显示在屏幕右上角的小浮窗上，同时托盘图标的 tooltip 也会同步滚动。

## 功能

- **按住右 Alt**：开始录音，开始实时识别，托盘图标变红，浮窗实时刷新识别文本
- **松开右 Alt**：停止录音，最终识别结果自动键入到当前光标处（剪贴板 + Ctrl+V）
- **托盘菜单**：
  - "复制最近一次识别结果"——把上次识别内容复制到剪贴板（不键入屏幕）
  - "退出"
- 基于 **FunASR Paraformer-large 流式识别 + ct-punc 标点模型**，完全本地运行，无需联网

## 安装

```bash
cd path/to/voice-input
python -m pip install -r requirements.txt
```

> 首次运行会自动下载模型到用户目录 `~/.cache/modelscope/`（ASR 主模型 ~881MB + 标点模型 ~290MB），需要联网一次。

## 启动

### 方式 A：直接命令行

```bash
python src/main.py
```

### 方式 B：无控制台窗口（推荐日常使用）

桌面双击运行。需要先建一次快捷方式（路径改成你本机的 Python 和工程目录）：

```powershell
# 见下方"桌面快捷方式"小节
```

启动成功后：

1. 系统托盘出现麦克风图标（黑底白麦）
2. 浮窗出现在屏幕右上角，显示「按住右 Alt 开始听写」
3. 弹出托盘通知："启动完成。按住右 ALT 开始听写。"
4. 在任何应用里按住右 Alt → 说话 → 松开 → 文本自动出现在光标处

## 按键

| 操作 | 行为 |
|---|---|
| 按住 **右 Alt** | 开始录音，浮窗实时刷新 |
| 松开 **右 Alt** | 停止，识别完成后键入 |
| 托盘菜单 → "复制最近一次识别结果" | 把上一次结果复制到剪贴板（不键入） |
| 托盘菜单 → "退出" | 关闭程序 |

> 注：白名单是 `alt_gr` 和 `alt_r`，左 Alt、通用 Alt、组合 Alt（Ctrl+Alt / Shift+Alt）都不会触发，避免误触。

## 模块

```
src/
├── main.py          # 集成：键盘监听 + 录音 + ASR + 托盘 + 浮窗
├── asr_engine.py    # FunASR 流式推理（含 ct-punc 本地标点）
├── audio_capture.py # sounddevice 录音
├── typer.py         # 文本键入（剪贴板 + Ctrl+V）
├── tray.py          # pystray 托盘（PIL 程序化绘制图标）
├── overlay.py       # tkinter 浮窗（右上角实时显示中间结果）
├── launcher.py      # 桌面快捷方式入口（无控制台窗口）
├── config.py        # 集中参数
└── log_util.py      # 日志
```

## 设计要点

- **键入走 Ctrl+V 而非直接 sendkeys**：最稳，中文 / 换行 / emoji 都 OK
- **浮窗只显示中间结果**：最终结果直接键入屏幕，避免覆盖已有文字
- **一次会话 = 一次完整推理**：录音期间流式显示，松开后用 `is_final=True` 重跑一次以拿到带标点的最终结果
- **本地标点**：`punc_model="ct-punc"` 让 ASR final 阶段直接产出带中文标点的文本，不再走外部 LLM

## 桌面快捷方式（无黑窗口）

1. 找到 `pythonw.exe` 的路径（通常 `C:\Users\<你>\AppData\Local\Microsoft\WindowsApps\pythonw.exe`）
2. 在桌面右键 → 新建快捷方式：
   - 目标：`"<pythonw.exe 路径>" "E:\ai-project\voice-input\src\launcher.py"`
   - 起始位置：`E:\ai-project\voice-input`
   - 窗口样式：最小化
3. 双击即可，**完全不出现黑色 cmd 窗口**

`launcher.py` 内部会自动：
- 把工作目录切到工程根
- 把 `src/` 加进 `sys.path`
- 启动失败时弹 Windows 消息框，而不是静默死掉

## 已知限制

- 模型推理约需 1~2GB 内存
- 首次启动：模型下载 + 预热 + 浮窗/Tk 初始化约 5~15 秒
- 如果你的应用不接受 Ctrl+V 粘贴（如某些游戏），键入会失败——用"复制最近一次识别结果"手动粘贴
- 仅在 Windows 上测过（托盘用 `pystray` 的 Windows 后端）

## 许可

MIT