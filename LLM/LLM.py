from openai import OpenAI
from typing import Iterator, Union


class LLM:
    """
    本地LLM接口（Ollama），通过 OpenAI 兼容 API 调用
    """

    def __init__(
        self,
        model: str = "qwen3:4b",
        base_url: str = "http://localhost:11434/v1",
        api_key: str = "ollama",  # Ollama 不校验 key，任意值即可 vLLM 不验证 key，随便填
    ):
        self.model = model
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
        )

        # 语音助手 system prompt=
        self.system_prompt = (
            "你是一个语音助手。"
            "内容不能瞎编，要基于事实。"
            "你承诺的行动必须真实可行，不能虚构功能。"
        )

    def chat(self, text: str) -> str:
        """
        普通对话（非流式）
        """
        try:
            print(f"LLM请求: model={self.model}, text={text}")
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": text}
                ],
                stream=False,
                timeout=60,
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
                timeout=60,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta is not None:
                    yield delta
        except Exception as e:
            yield f"LLM异常: {str(e)}"