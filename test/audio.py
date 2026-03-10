# filename: device_finder.py
import sounddevice as sd

devices = sd.query_devices()

for i, dev in enumerate(devices):
    if dev['max_input_channels'] > 0:
        print(f"[{i}] {dev['name']} (输入通道: {dev['max_input_channels']}, 采样率: {dev['default_samplerate']})")
            
    