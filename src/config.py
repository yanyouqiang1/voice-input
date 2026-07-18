"""配置：ASR 模型、采样率、键位等。"""
from __future__ import annotations
import os

# ASR 模型（FunASR 别名）
ASR_MODEL = os.environ.get("VOICE_INPUT_MODEL", "paraformer-zh-streaming")

# 推理设备
#   - USE_GPU=1 + ngpu=0：CPU
#   - USE_GPU=1 + ngpu=1：GPU（FunASR Paraformer 走 onnxruntime；需要装 onnxruntime-gpu + 与之匹配的 CUDA/cuDNN）
# 想用 GPU 还需 set VOICE_INPUT_USE_GPU=1
USE_GPU = os.environ.get("VOICE_INPUT_USE_GPU", "0") == "1"
ASR_NGPU = 1 if USE_GPU else 0
GPU_DEVICE_ID = int(os.environ.get("VOICE_INPUT_GPU_ID", "0"))

# 音频
SAMPLE_RATE = 16000          # 模型要求 16k
CHANNELS = 1
DTYPE = "int16"

# 按键 —— 我们接受左/右两侧的 Alt（因为硬件差异巨大，很多键盘的"右 Alt"在 Windows 上报的就是通用 alt）
TRIGGER_KEY_PRIMARY = "right alt"
TRIGGER_KEY_FALLBACKS = ["alt"]  # 兜底：把通用 alt 也当作触发键
LONG_PRESS_MIN_MS = 50       # 视为"按下"前需按住的最短时长

# 流式推理参数（FunASR streaming 模型）
CHUNK_SIZE = [0, 10, 5]      # [left, chunk_ms, right_ms]
ENCODER_CHUNK_LOOKBACK = 4   # encoder 看到的右侧块数(仅 chunk_size[0]>0 时生效)
DECODER_CHUNK_LOOKBACK = 1
# 一次性送过去也能识别——流式靠 chunk_size 是渐进送
FULL_CONTEXT_DECODE = False  # 松开时是否做整段二次解码以提升精度

# 托盘图标由 tray.py 内置 PIL 动态绘制（_make_default_icon / _make_listening_icon），
# 不依赖外部 PNG。如果以后想换静态图标，把文件放在 assets/ 下并取消下面这行注释即可：
# TRAY_ICON_PATH = os.path.join(os.path.dirname(__file__), "..", "assets", "mic.png")

# 本地标点：通过 Paraformer 的 punc_model="ct-punc" 在 ASR final 阶段顺带加标点，
# 不需要外部 API。模型 ~290MB，首次使用自动下载到 ~/.cache/modelscope。
PUNC_MODEL = os.environ.get("VOICE_INPUT_PUNC_MODEL", "ct-punc")
