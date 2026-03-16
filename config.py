# config.py

WAKEUP_KEYWORDS = ["小助手", "你好小助手", "hey 小助手"]
SAMPLE_RATE = 16000
DEVICE = "cuda:0"  # or "cpu"
ENERGY_THRESHOLD = 0.05
DEVICE_INPUT_INDEX = 18  # 根据实际情况修改，使用 python -m test.audio 查找正确的索引
MAX_BUFFER_DURATION_SEC = 20.0  # 音频缓冲区最大保留时长（秒）
# MODEL PATHS
VAD = './models/iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'
PARAFORMER = './models/iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch'
PUNC = './models/iic/punc_ct-transformer_cn-en-common-vocab471067-large'
STREAMING = './models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-online'
SENSEVOICE = './models/iic/SenseVoiceSmall'

# LLM API
OPENCLAW_REQUEST_KEY = "demo-001"

