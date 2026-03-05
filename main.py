import time
import numpy as np
import sounddevice as sd
import threading
from config import WAKEUP_KEYWORDS, SAMPLE_RATE, DEVICE, ENERGY_THRESHOLD, vad, paraformer, punc, streaming
from funasr_onnx import CT_Transformer, Paraformer

class VoiceAssistant:
    def __init__(self):
        print("正在加载模型...")
        self.asr = Paraformer(paraformer, batch_size=1, quantize=True)
        self.ct = CT_Transformer(punc)
        print("模型加载完成。")

        self.ENERGY_THRESHOLD = ENERGY_THRESHOLD
        # 共享状态
        self.buffer = np.array([], dtype=np.float32)
        self.buffer_lock = threading.Lock()
        self.capturing_command = False
        self.command_chunks: list[np.ndarray] = []
        self.chunks: list[np.ndarray] = []
        self.silence_duration  = 0

    @staticmethod
    def contains_wakeup_keyword(text: str) -> bool:
        """判断文本是否包含唤醒词"""
        for kw in WAKEUP_KEYWORDS:
            if kw in text:
                return True
        return False
    
    def calibrate_noise(self, duration=2.0, sample_rate=16000, chunk_size=512):
        """启动时采集 2 秒环境噪声，计算平均 RMS + 安全余量"""
        print("请保持安静，正在校准环境噪声...")
        noise_samples = []
        total_frames = int(duration * sample_rate / chunk_size)
        
        # 临时录音回调（仅用于校准）
        def temp_callback(indata, frames, time_info, status):
            if status:
                print(status)
            chunk = indata[:, 0].astype(np.float32)
            noise_samples.append(chunk)
        
        # 启动短暂录音（假设你用 sounddevice）
        import sounddevice as sd
        with sd.InputStream(
            callback=temp_callback,
            channels=1,
            samplerate=sample_rate,
            blocksize=chunk_size,
            dtype='float32'
        ):
            time.sleep(duration)
        
        # 计算平均噪声能量
        if noise_samples:
            all_noise = np.concatenate(noise_samples)
            avg_rms = np.sqrt(np.mean(all_noise ** 2))
            # 阈值 = 噪声均值 × 3~5 倍（安全余量）
            self.ENERGY_THRESHOLD = max(avg_rms * 4, 0.005)  # 至少 0.005 防过低
            print(f"✅ 噪声校准完成: avg_rms={avg_rms:.5f}, 阈值={self.ENERGY_THRESHOLD:.5f}")
        else:
            print("⚠️ 校准失败，使用默认阈值")

    def is_speech(self, frame):
        rms = np.sqrt(np.mean(frame ** 2))
        # print(f"RMS: {rms:.6f}")
        return rms > self.ENERGY_THRESHOLD
    
    def audio_callback(self, indata, frames, time_info, status):
        """录音回调，主线程持续执行"""
        if status:
            print(status)
        chunk = indata[:, 0].astype(np.float32)
        # print(f"录制到音频块，长度: {len(chunk)}")
        if self.is_speech(chunk):
            self.silence_duration  = 0
            with self.buffer_lock:
                self.chunks.append(chunk)
        else:
            # print("检测到静音，正在分析...")
            self.silence_duration  += 1
        if self.silence_duration  > 100:
            # print("当前处于待唤醒状态,正在等待唤醒词", WAKEUP_KEYWORDS)
            self.capturing_command = False
            self.chunks = []


    def detection_worker(self):
        """后台线程：实时识别唤醒词并在唤醒后收集命令"""
        print("后台唤醒检测线程已启动。")
        while True:
            time.sleep(0.1)
            # 认为一句话结束的条件：连续 15 个回调周期没有检测到语音输入
            if self.silence_duration  < 15:
                continue
            if not self.capturing_command:
                with self.buffer_lock:
                    buf = np.concatenate(self.chunks) if self.chunks else np.array([], dtype=np.float32)
                    self.chunks = []
                if len(buf) > 0:                        
                    # print("检测到音频输入，正在识别...", len(buf) / SAMPLE_RATE, "秒")
                    text = self.asr(buf)
                    if text:
                        text = text[0]["preds"]
                    else:
                        print("⚠️ ASR 未返回文本结果。")
                    if len(text) >= 2:
                        text = self.ct(text)[0]
                    '''
                    #=================================================
                    # debug_dir = "debug_audio"
                    # os.makedirs(debug_dir, exist_ok=True)
                    # timestamp = time.strftime("%Y%m%d-%H%M%S")
                    # base_name = f"buf_{timestamp}"
                    # wav_path = os.path.join(debug_dir, f"{base_name}.wav")
                    # txt_path = os.path.join(debug_dir, f"{base_name}.txt")
                    # sf.write(wav_path, buf, samplerate=16000)
                    # print(f"[DEBUG] 音频已保存: {wav_path}")
                    # with open(txt_path, "w", encoding="utf-8") as f:
                    #     f.write(text)
                    # print(f"[DEBUG] 文本已保存: {txt_path}")
                    #=================================================
                    '''
                    print(f"[唤醒识别结果] {text}")
                    if self.contains_wakeup_keyword(text):
                        print("✅ 唤醒成功！")
                        with self.buffer_lock:
                            self.capturing_command = True
                    

            if self.capturing_command:
                with self.buffer_lock:
                    buf = np.concatenate(self.chunks) if self.chunks else np.array([], dtype=np.float32)
                if len(buf) > 0:
                    # text = self.asr_model.generate(input=buf, batch_size_s=300)[0]["text"]
                    text = self.asr(buf)
                    if text:
                        text = text[0]["preds"]
                    else:
                        print("⚠️ ASR 未返回文本结果。")
                    if not text or len(text.strip()) < 2:
                        text = text.strip()
                    else:
                        text = self.ct(text)[0]

                    print(f"[用户指令] {text}")
                    if text:
                        print("🤖 回复：好的，我已经收到你的指令了！")
                        if "退出" in text or "结束" in text:
                            running = False
                            print("👋 再见！")
                        elif "时间" in text:
                            from datetime import datetime
                            now = datetime.now().strftime("%Y年%m月%d日 %H点%M分")
                            print(f"🕒 当前时间是：{now}")
                    else:
                        print("⚠️ 未检测到有效指令。")
                # print("-" * 40)
                self.chunks = []
                

    def run(self):
        """启动录音流并让后台线程负责分析"""
        detection_thread = threading.Thread(target=self.detection_worker, daemon=True)
        detection_thread.start()

        with sd.InputStream(
            channels=1,
            samplerate=SAMPLE_RATE,
            callback=self.audio_callback,
            blocksize=int(SAMPLE_RATE * 0.03),
        ):
            print("开始录音，主线程负责采集音频。")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                print("\n👋 退出程序。")


if __name__ == "__main__":
    assistant = VoiceAssistant()
    # assistant.calibrate_noise() 
    try:
        assistant.run()
    except KeyboardInterrupt:
        print("\n👋 退出程序。")
