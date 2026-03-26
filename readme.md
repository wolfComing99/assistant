# 快速开始

```
source /opt/conda/miniforge3/bin/activate && conda activate det

# 如需新建环境
conda create -n det python=3.10 -y

conda activate det

pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118

# 先安装funasr，用官方源
pip install funasr -i https://pypi.org/simple/

# 再安装剩余依赖
pip install -r requirements.txt -i https://pypi.org/simple/

```

# 快速启动
```
source /opt/conda/miniforge3/bin/activate && conda activate det

# 如未下载模型，先执行
# ollama pull qwen2.5:1.5b

ollama serve
python main.py
```

# 本地回复模型

项目现已默认使用本地 Ollama 服务作为回复模型，默认模型为 qwen2.5:1.5b。

适合当前机器狗环境的快速方案：

```
source /opt/conda/miniforge3/bin/activate && conda activate det

# 确认 Ollama 已安装
ollama --version

# 启动本地推理服务
ollama serve
```

首次使用前，另开一个终端下载模型：

```
source /opt/conda/miniforge3/bin/activate && conda activate det
ollama pull qwen2.5:1.5b
```

如果你更看重效果而不是首字响应速度，可以改成：

```
ollama pull qwen2.5:3b
```

当前默认配置位于 config.py：

```
LLM_MODEL = "qwen2.5:1.5b"
LLM_BASE_URL = "http://127.0.0.1:11434/v1"
LLM_API_KEY = "ollama"
```
