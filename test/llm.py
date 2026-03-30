from LLM.LLM import LLM
from config import LLM_MODEL, LLM_BASE_URL, LLM_API_KEY
import time

assist = LLM(model=LLM_MODEL, base_url=LLM_BASE_URL, api_key=LLM_API_KEY)

while True:

    text = input("用户: ")

    if text == "退出":
        break

    start_time = time.perf_counter()
    reply = assist.chat(text)
    total_time = time.perf_counter() - start_time

    print("助手:", reply)
    print(f"总耗时: {total_time:.2f}s")


