from modelscope import snapshot_download
#标点符号恢复模型
# model = 'iic/punc_ct-transformer_cn-en-common-vocab471067-large'

# 非实时ASR 模型
# model = 'iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch'

# VAD 模型
# model = 'iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'

# 实时ASR 模型
# model = 'iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-online'

for model in ['iic/punc_ct-transformer_cn-en-common-vocab471067-large',
              'iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch',
              'iic/speech_fsmn_vad_zh-cn-16k-common-pytorch']:
    model_dir = snapshot_download(
        model,
        cache_dir='./models'  # 会自动创建子文件夹
    )
    print("模型已下载到:", model_dir)