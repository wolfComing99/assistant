import time
import numpy as np
import sounddevice as sd
import threading
from enum import Enum
from queue import Queue, Empty
from LLM.openclaw import OpenClawClient
from config import WAKEUP_KEYWORDS, SAMPLE_RATE, ENERGY_THRESHOLD, DEVICE_INPUT_INDEX, PARAFORMER, PUNC, VAD, OPENCLAW_REQUEST_KEY
from funasr_onnx import CT_Transformer, Paraformer, Fsmn_vad_online


# ==============================
# 状态机
# ==============================

class State(Enum):
    LISTEN_WAKEUP = 0
    DIALOG_MODE = 1


# ==============================
# 语音助手
# ==============================

class VoiceAssistant:

    def __init__(self):

        print("正在加载模型...")
        self.asr = Paraformer(PARAFORMER, batch_size=1, quantize=True)
        self.ct = CT_Transformer(PUNC)
        self.vad = Fsmn_vad_online(VAD, batch_size=1, quantize=True)
        self.llm = OpenClawClient()
        self.cache = {'in_cache': []}
        self.flag = False
        print("模型加载完成。")

        self.energy_threshold = ENERGY_THRESHOLD

        # 线程安全队列
        self.audio_queue = Queue()

        # 状态机
        self.state = State.LISTEN_WAKEUP

        # 控制变量
        self.running = True

        # 当前句缓存
        self.current_sentence = []

        # 静音检测
        self.silence_blocks = 0
        self.silence_limit_sentence = 15        # 句子结束判断（约0.45s）
        self.silence_limit_dialog = 200        # 对话超时退出（约6s）

        self.dialog_silence_blocks = 0


    # ==============================
    # 基础工具函数
    # ==============================

    def contains_wakeup_keyword(self, text: str) -> bool:
        return any(kw in text for kw in WAKEUP_KEYWORDS)

    # def is_speech(self, frame: np.ndarray) -> bool:
    #     rms = np.sqrt(np.mean(frame ** 2))
    #     return rms > self.energy_threshold
    
    def is_speech(self, chunk, cache) -> bool:
        # 使用 VAD 模型判断是否有语音
        res = self.vad(audio_in=chunk, param_dict=cache)
        # print(f"VAD 输出: {res}")
        if res:
            print(res)
            for star, end in res[0]:
                if star >= 0 and end == -1:
                    self.flag = True
                elif end >= 0 and star == -1:
                    self.flag = False
        return self.flag  

    # ==============================
    # 音频采集回调
    # ==============================

    def audio_callback(self, indata, frames, time_info, status):
        if status:
            print(status)

        chunk = indata[:, 0].astype(np.float32)
        self.audio_queue.put(chunk)


    # ==============================
    # 后台检测线程
    # ==============================

    def detection_worker(self):

        print("后台线程已启动")

        while self.running:

            try:
                chunk = self.audio_queue.get(timeout=0.1)
            except Empty:
                continue
            
            if self.is_speech(chunk, self.cache):
                self.current_sentence.append(chunk)
                self.silence_blocks = 0
                if self.state == State.DIALOG_MODE:
                    self.dialog_silence_blocks = 0
            else:
                self.silence_blocks += 1
                if self.state == State.DIALOG_MODE:
                    self.dialog_silence_blocks += 1

            # ==========================
            # 句子结束判定
            # ==========================

            if self.silence_blocks < self.silence_limit_sentence:
                continue

            if self.current_sentence:
                sentence_audio = np.concatenate(self.current_sentence)
                self.current_sentence = []
                self.silence_blocks = 0
                self.cache = {'in_cache': []}  # 重置 VAD 缓存

                text = self.asr(sentence_audio)
                if text:
                    text = text[0]["preds"]
                else:
                    continue

                if len(text) >= 2:
                    text = self.ct(text)[0]

                print(f"[识别结果] {text}")

                self.process_text(text)

            # ==========================
            # 对话模式静音超时
            # ==========================

            if self.state == State.DIALOG_MODE:
                if self.dialog_silence_blocks > self.silence_limit_dialog:
                    print("⏳ 长时间未说话，退出对话模式")
                    self.state = State.LISTEN_WAKEUP
                    self.dialog_silence_blocks = 0


    # ==============================
    # 文本处理（状态机核心）
    # ==============================

    def process_text(self, text: str):

        if self.state == State.LISTEN_WAKEUP:

            if self.contains_wakeup_keyword(text):
                print("✅ 唤醒成功，进入对话模式")
                self.state = State.DIALOG_MODE
                self.handle_dialog(text)
            else:
                print("未检测到唤醒词")

        elif self.state == State.DIALOG_MODE:

            # 用户主动退出
            if "退出" in text or "结束" in text:
                print("👋 已退出对话模式")
                self.state = State.LISTEN_WAKEUP
                return

            # 正常多轮交互
            self.handle_dialog(text)


    # ==============================
    # 对话处理
    # ==============================
      
    def handle_dialog(self, text):

        print("用户:", text)

        try:
            result = self.llm.chat(OPENCLAW_REQUEST_KEY, text)
            # 接口约定返回 JSON key-value，优先取配置的请求 key 对应字段。
            reply = str(result.get(OPENCLAW_REQUEST_KEY) or next(iter(result.values()), ""))
        except Exception as e:
            reply = f"LLM接口异常: {str(e)}"

        print("助手:", reply)

    # ==============================
    # 主函数
    # ==============================

    def run(self):

        thread = threading.Thread(
            target=self.detection_worker,
            daemon=True
        )
        thread.start()

        with sd.InputStream(
            device=DEVICE_INPUT_INDEX,
            channels=1,
            samplerate=SAMPLE_RATE,
            callback=self.audio_callback,
            blocksize=int(SAMPLE_RATE * 0.03),
        ):
            print("🎙 开始监听唤醒词...")
            try:
                while self.running:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                self.running = False

        print("程序结束")


# ==============================
# 入口
# ==============================

if __name__ == "__main__":
    assistant = VoiceAssistant()
    assistant.run()