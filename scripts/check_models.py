"""Phase 1 experiment. Usage: python scripts/check_models.py [model-id]

Without a model ID it lists models. With one it makes a free-tier test call.
"""
import os
import sys

from openai import OpenAI

client = OpenAI(
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key=os.environ["GEMINI_API_KEY"],
    timeout=60,
)

if len(sys.argv) < 2:
    for model in client.models.list():
        print(model.id)
else:
    reply = client.chat.completions.create(
        model=sys.argv[1],
        messages=[{"role": "user", "content": "Say hello."}],
        max_tokens=200,
    )
    print("answered by:", reply.model)
    print("usage:", reply.usage)
    print("answer:", reply.choices[0].message.content)
