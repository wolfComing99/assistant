import time
import os
import csv
import numpy as np
import sounddevice as sd
import threading
from enum import Enum
from collections import deque
from queue import Queue, Empty

# DeepFilterNet 在当前环境下强制使用 CPU，避免 CUDA 架构不兼容报错
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import torch
from df import enhance, init_df
from LLM.LLM import LLM
from config import WAKEUP_KEYWORDS, SAMPLE_RATE, DEVICE_INPUT_INDEX, PARAFORMER, PUNC, VAD, ENABLE_DENOISE, ENABLE_SAVE_DEBUG_AUDIO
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
        self.enable_denoise = ENABLE_DENOISE
        self.enable_save_debug_audio = ENABLE_SAVE_DEBUG_AUDIO
        self.df_model = None
        self.df_state = None
        if self.enable_denoise:
            self.df_model, self.df_state, _ = init_df()
        self.llm = LLM()
        print("模型加载完成。")

        # 线程安全队列
        self.audio_queue = Queue()

        # 状态机
        self.state = State.LISTEN_WAKEUP

        # 控制变量
        self.running = True

        # 当前句缓存
        self.current_sentence = []

        # VAD 头尾补偿，减少句首句尾截断
        self.cache = {'in_cache': []}
        self.speeching = False
        self.head_padding_chunks = 10   # 约 300ms（10 * 30ms）
        self.tail_padding_chunks = 10  # 约 300ms（10 * 30ms）
        self.pre_speech_buffer = deque(maxlen=self.head_padding_chunks)
        self.is_silence = self.tail_padding_chunks

        # 对话超时检测
        self.dialog_timeout_seconds = 60
        self.dialog_silence_started_at = None
        # debug 音频保存
        self.debug_audio_dir = "./debug_audio"
        os.makedirs(self.debug_audio_dir, exist_ok=True)
        self.debug_audio_index = 0


    def reset_sentence_state(self):
        self.current_sentence = []
        self.is_silence = self.tail_padding_chunks
        self.cache = {'in_cache': []}

    def save_debug_audio_input(self, asr_audio: np.ndarray):
        """保存每句送入 ASR 的音频。"""
        try:
            import soundfile as sf

            self.debug_audio_index += 1
            asr_name = f"asr_{self.debug_audio_index:04d}_input.wav"
            asr_path = os.path.join(self.debug_audio_dir, asr_name)
            sf.write(asr_path, asr_audio, SAMPLE_RATE)
            print(f"[DEBUG] 已保存ASR输入音频: {asr_path}")
            return asr_path
        except Exception as e:
            print(f"[WARN] 保存调试音频失败: {e}")
            return None

    def save_debug_audio_compare(self, before_audio: np.ndarray, after_audio: np.ndarray):
        """保存每句降噪前后音频，便于对比调试。"""
        try:
            import soundfile as sf

            self.debug_audio_index += 1
            before_name = f"asr_{self.debug_audio_index:04d}_before.wav"
            after_name = f"asr_{self.debug_audio_index:04d}_after.wav"
            before_path = os.path.join(self.debug_audio_dir, before_name)
            after_path = os.path.join(self.debug_audio_dir, after_name)
            sf.write(before_path, before_audio, SAMPLE_RATE)
            sf.write(after_path, after_audio, SAMPLE_RATE)
            print(f"[DEBUG] 已保存对比音频: {before_path} | {after_path}")
            return before_path, after_path
        except Exception as e:
            print(f"[WARN] 保存调试音频失败: {e}")
            return None



    # ==============================
    # 基础工具函数
    # ==============================

    def contains_wakeup_keyword(self, text: str) -> bool:
        return any(kw in text for kw in WAKEUP_KEYWORDS)

    
    def is_speech(self, chunk, cache) -> bool:
        # 使用 VAD 模型判断是否有语音
        res = self.vad(audio_in=chunk, param_dict=cache)
        # print(f"VAD 输出: {res}")
        if res:
            print(res)
            for star, end in res[0]:
                if star >= 0 and end == -1:
                    self.speeching = True
                elif end >= 0 and star == -1:
                    self.speeching = False
        return self.speeching

    def on_speech_chunk(self, chunk):
        # 语音段开始时，把前置缓冲一起拼上，补偿句首
        if not self.current_sentence and self.pre_speech_buffer:
            self.current_sentence.extend(self.pre_speech_buffer)
            self.pre_speech_buffer.clear()

        self.current_sentence.append(chunk)
        self.is_silence = self.tail_padding_chunks  # 重置尾音补偿计数

        if self.state == State.DIALOG_MODE:
            self.dialog_silence_started_at = None

    def on_silence_chunk(self, chunk):
        # 尚未进入语音段时，持续缓存少量前导音频
        if not self.current_sentence:
            self.pre_speech_buffer.append(chunk)
            if self.state == State.DIALOG_MODE and self.dialog_silence_started_at is None:
                self.dialog_silence_started_at = time.monotonic()
        elif self.is_silence > 0:
            self.current_sentence.append(chunk)
            self.is_silence -= 1

    def transcribe_current_sentence(self):
        if not self.current_sentence:
            return None

        sentence_audio = np.concatenate(self.current_sentence)
        sentence_audio_before = sentence_audio.copy()
        self.reset_sentence_state()

        if self.enable_denoise:
            sentence_audio = self.denoise_audio(sentence_audio)

        if self.enable_save_debug_audio:
            if self.enable_denoise:
                # 启用降噪时，保存降噪前后两份音频
                self.save_debug_audio_compare(sentence_audio_before, sentence_audio)
            else:
                # 未启用降噪时，保存送入 ASR 前的音频
                self.save_debug_audio_input(sentence_audio_before)

        result = self.asr(sentence_audio)
        if not result:
            return None

        text = result[0]["preds"]
        if len(text) >= 2:
            text = self.ct(text)[0]
        return text

    def denoise_audio(self, audio: np.ndarray) -> np.ndarray:
        """使用 DeepFilterNet 对整句音频做降噪。"""
        audio_tensor = torch.from_numpy(audio).float().unsqueeze(0)
        with torch.no_grad():
            enhanced = enhance(self.df_model, self.df_state, audio_tensor)
        return enhanced.squeeze(0).cpu().numpy().astype(np.float32)

    def check_dialog_timeout(self):
        if self.state != State.DIALOG_MODE:
            return

        if self.dialog_silence_started_at is None:
            return

        if time.monotonic() - self.dialog_silence_started_at >= self.dialog_timeout_seconds:
            print("⏳ 长时间未说话，退出对话模式")
            self.state = State.LISTEN_WAKEUP
            self.dialog_silence_started_at = None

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
                self.check_dialog_timeout()
                continue
            
            speech_active = self.is_speech(chunk, self.cache)

            if speech_active:
                self.on_speech_chunk(chunk)
            else:
                self.on_silence_chunk(chunk)
                self.check_dialog_timeout()

            # ==========================
            # 句子结束判定
            # ==========================
            if self.is_silence == 0 and self.current_sentence:
                text = self.transcribe_current_sentence()
                if text:
                    print(f"[识别结果] {text}")
                    self.process_text(text)

            


    # ==============================
    # 文本处理（状态机核心）
    # ==============================

    def process_text(self, text: str):
        if self.state == State.LISTEN_WAKEUP and not self.contains_wakeup_keyword(text):
            print("未检测到唤醒词")
            return

        if self.state == State.LISTEN_WAKEUP:
            print("✅ 唤醒成功，进入对话模式")
            self.state = State.DIALOG_MODE
            self.dialog_silence_started_at = time.monotonic()

        # 用户主动退出
        if "退出" in text or "结束" in text:
            print("👋 已退出对话模式")
            self.state = State.LISTEN_WAKEUP
            self.dialog_silence_started_at = None
            return

        # 正常多轮交互
        self.handle_dialog(text)


    # ==============================
    # 对话处理
    # ==============================
      
    def handle_dialog(self, text):

        print("用户:", text)

        # reply = self.llm.chat(text)
        reply = '这是一个测试回复。'  # 模拟回复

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
            latency='low'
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