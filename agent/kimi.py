import os
import requests
from dotenv import load_dotenv

load_dotenv()

#kimi k2 — newer and smarter than v1
MODEL = "moonshot-v1-32k"
URL = "https://api.moonshot.ai/v1/chat/completions"


def chat(messages: list[dict], system_prompt: str | None = None) -> str:
    #build the full message list, system prompt goes first if we have one
    full_messages = []
    if system_prompt:
        full_messages.append({"role": "system", "content": system_prompt})
    full_messages.extend(messages)

    headers = {
        "Authorization": f"Bearer {os.environ['MOONSHOT_API_KEY']}",
        "Content-Type": "application/json",
    }

    data = {
        "model": MODEL,
        "messages": full_messages,
    }

    resp = requests.post(URL, headers=headers, json=data, timeout=30)
    if resp.status_code != 200:
        print("kimi error:", resp.text)
        return "sorry, something broke on my end"

    return resp.json()["choices"][0]["message"]["content"]
