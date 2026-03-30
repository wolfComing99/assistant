# config.py
WAKEUP_KEYWORDS = ["小助手", "你好小助手", "hey 小助手"]
SAMPLE_RATE = 16000
DEVICE_INPUT_INDEX = 8  # 根据实际情况修改，使用 device_finder.py 查找正确的索引
ENABLE_DENOISE = False # 是否启用降噪功能，启用后会使用 deepfilternet 进行降噪处理
ENABLE_SAVE_DEBUG_AUDIO = True # 是否保存调试音频文件，启用后会保存原始录音和降噪后的音频，便于调试和分析


# MODEL PATHS
VAD = './models/iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'
PARAFORMER = './models/iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch'
PUNC = './models/iic/punc_ct-transformer_cn-en-common-vocab471067-large'
STREAMING = './models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-online'
SENSEVOICE = './models/iic/SenseVoiceSmall'

