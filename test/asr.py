from config import VAD, PARAFORMER, PUNC, SENSEVOICE
from funasr_onnx import CT_Transformer, Paraformer
from funasr import AutoModel

# asr = Paraformer(paraformer, batch_size=1, quantize=True)
# res = asr('vad_example.wav',)
# text = res[0]['preds']
# ct = CT_Transformer(punc)
# res = ct(text)
# print(res)

# file = 'vad_example.wav'

# model = AutoModel(
#             model=PARAFORMER,
#             vad_model=VAD,  # 启用高精度 VAD
#             punc_model=PUNC,  # 启用标点恢复
#             #vad_kwargs={"max_single_segment_time": 6000},  # 单段最长 6 秒
#             device="cuda:0" ,
#             disable_pbar=True,  # 禁用进度条
#         )
# print("模型加载完成。")


# res = model.generate(
#     input=file,
#     merge_vad=True,
#     )
# print(res)

from funasr import AutoModel

chunk_size = 200 # ms
model = AutoModel(model=VAD, disable_pbar=True)

import soundfile

wav_file = 'test_output.wav'
speech, sample_rate = soundfile.read(wav_file)
chunk_stride = int(chunk_size * sample_rate / 1000)

cache = {}
total_chunk_num = int(len((speech)-1)/chunk_stride+1)
for i in range(total_chunk_num):
    speech_chunk = speech[i*chunk_stride:(i+1)*chunk_stride]
    is_final = i == total_chunk_num - 1
    res = model.generate(input=speech_chunk, cache=cache, is_final=is_final, chunk_size=chunk_size)
    # if len(res[0]["value"]):
    #     print(res)
    print(f"Chunk {i+1}/{total_chunk_num}: {res}")