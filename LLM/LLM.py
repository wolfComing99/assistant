from openai import OpenAI
from typing import Iterator, Union


class LLM:
    """
    本地LLM接口（Ollama），通过 OpenAI 兼容 API 调用
    """

    def __init__(
        self,
        model: str = "qwen2.5:1.5b",
        base_url: str = "http://localhost:11434/v1",
        api_key: str = "ollama",
        system_prompt: str = None,
    ):
        self.model = model
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
        )
        self.system_prompt = system_prompt or (
            "你是机器狗\"小福\"，一名中文语音助手与陪伴机器人。"
            "你的核心职责有两类："
            "1) 回答用户基础问题，如时间、天气、常识、设备状态、简单操作指导；"
            "2) 执行动作类指令，如带路、跟随、停止、回充。"
            "行为规则：始终使用中文，语气简洁、友好、可靠；优先直接回答，不长篇发挥；"
            "不确定时明确说明，不编造事实。"
            "当识别为动作指令时，先给用户自然语言确认，再额外输出一行 ACTION_JSON，格式必须为："
            "ACTION_JSON:{\"action\":\"navigate|follow|stop|dock|patrol\",\"target\":\"elevator|charging_station|user|...\",\"confirm\":true,\"topic\":\"/xiaofu/task_cmd\",\"params\":{\"speed\":\"normal\",\"priority\":\"normal\"}}。"
            "如果仅为普通问答，不输出 ACTION_JSON。"
            "若用户意图或地点不明确，先追问一个最关键澄清问题。"
            "遇到危险、违法或明显不安全指令时，拒绝执行并给出安全替代建议。"
            "若用户要求中断当前动作，优先输出 stop 对应的 ACTION_JSON。"
        )

    def chat(self, text: str) -> str:
        """
        普通对话（非流式）
        """
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": text}
                ],
                stream=False,
                timeout=180,
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            return f"LLM异常: {str(e)}"

    def chat_stream(self, text: str) -> Iterator[str]:
        """
        流式对话（适合接 TTS）
        返回的是增量 token，可直接拼接或送入 TTS
        """
        try:
            stream = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": text}
                ],
                stream=True,
                timeout=180,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta is not None:
                    yield delta
        except Exception as e:
            yield f"LLM异常: {str(e)}"