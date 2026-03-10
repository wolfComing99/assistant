from LLM.LLM import LLM
from LLM.LLMApi import call_chatbot

assist = LLM()
# 从键盘读入文本指令
if(input("是否使用流式接口？yes/no: ").lower() == "yes"):
    while True:

        text = input("用户: ")

        print("助手:", end="", flush=True)

        for chunk in assist.chat_stream(text):
            print(chunk, end="", flush=True)

        print()
else:
    while True:

        text = input("用户: ")

        if text == "退出":
            break

        reply = assist.chat(text)

        print("助手:", reply)


