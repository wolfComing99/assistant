import numpy as np
from df import enhance, init_df
from df.io import load_audio, save_audio
import os

"""
前置工作
# 安装 Rust（Linux/macOS）
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source $HOME/.cargo/env

# 安装 deepfilternet
pip install deepfilternet
"""
os.environ["CUDA_VISIBLE_DEVICES"] = "-1" 
# 初始化模型（自动下载预训练权重）
model, df_state, _ = init_df()

# 加载音频（支持 16kHz/48kHz，单声道）
noisy, info = load_audio("yuanshi.wav", sr=df_state.sr())

# load_audio 返回 [C, T]，这里统一转成单声道 [1, T]
if noisy.ndim == 2:
    if noisy.shape[0] > 1:
        noisy = noisy.mean(dim=0, keepdim=True)
elif noisy.ndim == 1:
    noisy = noisy.unsqueeze(0)

duration_sec = noisy.shape[-1] / df_state.sr()
print(
	f"原始音频采样率: {info.sample_rate} Hz, 模型采样率: {df_state.sr()} Hz, 长度: {duration_sec:.2f} 秒"
)

if noisy.shape[-1] == 0:
	raise ValueError("输入音频为空，请检查 yuanshi.wav 是否有效。")

# 降噪（核心！）
enhanced = enhance(model, df_state, noisy)
print("降噪完成。")
# 保存
save_audio("enhanced.wav", enhanced, df_state.sr())
