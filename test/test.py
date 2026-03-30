# test_samplerate.py
import sounddevice as sd
import numpy as np
import soundfile as sf

SAMPLE_RATE = 16000
DURATION = 3  # 录3秒

print("🎤 准备录音 3 秒（请说‘测试采样率’）...")
recording = sd.rec(
    int(DURATION * SAMPLE_RATE),
    samplerate=SAMPLE_RATE,
    channels=1,
    dtype='float32',
    latency='low'
)
sd.wait()
print(f"✅ 实际使用的采样率: {sd.query_devices(sd.default.device[0])['default_samplerate']}")

# 保存
sf.write("test_output.wav", recording, samplerate=SAMPLE_RATE)
print("💾 已保存为 test_output.wav")