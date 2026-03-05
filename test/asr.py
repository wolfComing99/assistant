from funasr import AutoModel

# model_dir = './models/iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch'
# model_dir = './models/iic/punc_ct-transformer_cn-en-common-vocab471067-large'
model_dir = './models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-online'
model = AutoModel(model=model_dir, disable_update=True)
res = model.generate(input='vad_example.wav', cache={}, batch_size_s=0)
print(res)
# text = res[0]["text"]
# print(text)