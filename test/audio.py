# filename: device_finder.py
# import sounddevice as sd

# devices = sd.query_devices()

# for i, dev in enumerate(devices):
#     if dev['max_input_channels'] > 0:
#         print(f"[{i}] {dev['name']} (输入通道: {dev['max_input_channels']}, 采样率: {dev['default_samplerate']})")
            
    
import sounddevice as sd
import numpy as np
import time
import soundfile as sf
# 设置参数
duration = 3.0          # 录音时长（秒）
sample_rate = 16000     # 采样率（Hz），可改为 44100 或 48000
device_id = 18        # 使用默认输入设备；若要指定，填入你的设备索引，如 18

print("正在列出可用输入设备...")
devices = sd.query_devices()
for i, dev in enumerate(devices):
    # if dev['max_input_channels'] > 0:
    print(f"[{i}] {dev['name']} (采样率: {dev['default_samplerate']}) 输入通道: {dev['max_input_channels']}")




# audio_data = sd.rec(
#     int(duration * sample_rate),
#     samplerate=sample_rate,
#     channels=1,
#     dtype='float32',
#     device=device_id
# )
# sd.wait()

# # 直接保存 float32（WAV 也支持），或保持默认
# sf.write("test_recording.wav", audio_data, sample_rate)
# print("✅ 音频已保存为 test_recording.wav")