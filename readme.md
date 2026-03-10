# 快速开始

```
D:\env\conda\Scripts\activate && conda activate base

conda create -n assist python=3.10 -y

conda activate assist

pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118

pip3 install -r requirements.txt

```



main.py:debug版
main2.py:onnx版
main3.py:原生funasr
