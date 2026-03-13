from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict

import requests


@dataclass
class OpenClawClient:
	"""
	外部 HTTP LLM 接口客户端。

	请求格式：
	- POST /chat
	- Header: Content-Type: application/json
	- Body: JSON key-value
	- Response: JSON key-value
	"""

	base_url: str = "http://118.178.33.170:8080"
	endpoint: str = "/chat"
	timeout: int = 30

	def _url(self) -> str:
		return f"{self.base_url.rstrip('/')}{self.endpoint}"

	def chat(self, key: str, text: str) -> Dict[str, Any]:
		"""
		按 key-value 发送请求。
		例如：key="demo-001", text="今天福州天气"
		"""
		payload = {key: text}
		response = requests.post(
			self._url(),
			json=payload,
			headers={"Content-Type": "application/json"},
			timeout=self.timeout,
		)
		response.raise_for_status()

		# 服务端约定返回 JSON key-value
		data = response.json()
		if not isinstance(data, dict):
			raise ValueError(f"接口返回不是 JSON 对象: {data!r}")
		return data


if __name__ == "__main__":
	client = OpenClawClient()
	result = client.chat("demo-001", "今天福州天气")
	print(result)
