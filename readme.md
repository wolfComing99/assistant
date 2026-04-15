# 🤖 小福语音助手

一个基于本地 AI 的中文语音交互系统，专为机器狗"小福"设计。支持语音唤醒、实时语音识别、智能对话和动作指令控制。

## Todo
动作指令控制

## 📁 项目结构

```
.
├── main.py              # 主程序入口
├── config.py            # 配置文件（唤醒词、麦克风、模型路径等）
├── requirements.txt     # Python 依赖
├── LLM/                 # 大语言模型接口
│   └── LLM.py          # Ollama/OpenAI 兼容接口
├── utils/               # 工具函数
│   └── modelscope.py   # 模型下载脚本
└── test/                # 测试脚本
    ├── asr.py          # 语音识别测试
    ├── tts.py          # 语音合成测试
    └── llm.py          # LLM 测试
```

## 🚀 快速开始

### 1. 环境准备

```bash
# 创建 Conda 环境（推荐 Python 3.10）
conda create -n det python=3.10 -y
conda activate det

# 安装 PyTorch（CUDA 11.8 版本）
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118

# 安装项目依赖
pip install -r requirements.txt
```

### 2. 下载模型

```bash
# 自动下载语音识别模型（Paraformer、VAD、标点恢复等）
python -m utils.modelscope
```

### 3. 配置麦克风

编辑 `config.py`，设置正确的麦克风索引：

```python
DEVICE_INPUT_INDEX = 5  # 根据你的设备修改
```

> 💡 使用 `python -m sounddevice` 查看可用音频设备列表

### 4. 启动本地 LLM 服务

```bash
# 确保已安装 Ollama
ollama --version

# 启动 Ollama 服务
ollama serve

# 下载默认模型（首次使用）
ollama pull qwen2.5:1.5b
```

### 5. 运行语音助手

```bash
python main.py
```

## ⚙️ 配置说明

在 `config.py` 中可以自定义以下选项：

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `WAKEUP_KEYWORDS` | 唤醒词列表 | `["小助手", "你好小助手"]` |
| `DEVICE_INPUT_INDEX` | 麦克风设备索引 | `5` |
| `ENABLE_DENOISE` | 启用音频降噪 | `False` |
| `ENABLE_SAVE_DEBUG_AUDIO` | 保存调试音频 | `True` |

### LLM 配置

```python
# config.py
LLM_MODEL = "qwen2.5:1.5b"           # 使用的模型名称
LLM_BASE_URL = "http://127.0.0.1:11434/v1"  # Ollama API 地址
LLM_API_KEY = "ollama"               # API 密钥（Ollama 可任意填写）
```

## 🎯 使用示例

启动后，对着麦克风说出唤醒词：

**用户**："小助手，今天天气怎么样？"  
**小福**："您好！我是小福，今天天气..."

**用户**："带我去电梯"  
**小福**："好的，我带您去电梯。"  
`ACTION_JSON:{"action":"navigate","target":"elevator",...}`

## 🛠️ 模型说明

本项目使用以下开源模型：

| 模型 | 用途 | 来源 |
|------|------|------|
| Paraformer-large | 中文语音识别 | 阿里 FunASR |
| FSMN-VAD | 语音活动检测 | 阿里 FunASR |
| CT-Transformer | 标点恢复 | 阿里 FunASR |
| Qwen2.5 | 大语言对话 | 阿里通义千问 |
| DeepFilterNet | 音频降噪 | GitHub 开源 |

## 📝 注意事项

1. **首次运行**会自动下载约 1GB 的语音识别模型
2. **麦克风权限**：确保系统已授予麦克风访问权限
3. **Ollama 服务**：运行前需确保 `ollama serve` 已启动
4. **CUDA 兼容性**：如遇到 CUDA 报错，项目已强制使用 CPU 运行降噪模块

## 🔧 故障排查

| 问题 | 解决方案 |
|------|----------|
| 找不到麦克风 | 检查 `DEVICE_INPUT_INDEX` 配置，运行 `python -m sounddevice` 查看设备 |
| 语音识别率低 | 尝试启用 `ENABLE_DENOISE = True`，或检查麦克风质量 |
| LLM 连接失败 | 确认 Ollama 服务已启动：`curl http://localhost:11434/api/tags` |
| 模型下载慢 | 使用 ModelScope 镜像加速，已配置在 `utils/modelscope.py` |

## 📄 许可证

本项目基于开源模型和工具构建，遵循各组件的原始许可证。
