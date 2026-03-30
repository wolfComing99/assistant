from __future__ import annotations

from dataclasses import dataclass
import time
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
    # 测试响应速度
	for i in range(10):
		start_time = time.time()
		try:
			text = "把我带到电梯口"
			print(f"请求 {i+1}: 发送 '{text}'")
			result = client.chat("demo-001", text)
			print(f"响应 {i+1}: {result}")
		except Exception as e:
			print(f"请求异常: {e}")
		elapsed = time.time() - start_time
		print(f"响应时间: {elapsed:.2f} 秒")
	# while True:
	# 	text = input("请输入对话内容 (输入 '退出' 结束): ")
	# 	if "退出" in text:
	# 		print("已退出测试")
	# 		break
	# 	try:
	# 		result = client.chat("demo-001", text)
	# 		reply = str(result.get("demo-001") or next(iter(result.values()), ""))
	# 		print(f"助手回复: {reply}")
	# 	except Exception as e:
	# 		print(f"请求异常: {e}")