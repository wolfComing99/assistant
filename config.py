# config.py

WAKEUP_KEYWORDS = ["小助手", "你好小助手", "hey 小助手"]
SAMPLE_RATE = 16000
DEVICE = "cuda:0"  # or "cpu"
ENERGY_THRESHOLD = 0.05
vad = './models/iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'
paraformer = './models/iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch'
punc = './models/iic/punc_ct-transformer_cn-en-common-vocab471067-large'
streaming = './models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-online'
