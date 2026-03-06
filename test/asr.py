from config import paraformer, punc
from funasr_onnx import CT_Transformer, Paraformer

asr = Paraformer(paraformer, batch_size=1, quantize=True)
res = asr('vad_example.wav',)
text = res[0]['preds']
ct = CT_Transformer(punc)
res = ct(text)
print(res)