"""The only module that talks to the model provider, so it can be swapped."""
import os
from functools import lru_cache

from openai import OpenAI

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


@lru_cache
def client() -> OpenAI:
    return OpenAI(base_url=BASE_URL, api_key=os.environ["GEMINI_API_KEY"], timeout=60)


class Gateway:
    def complete(self, model: str, messages: list[dict], **settings):
        return client().chat.completions.create(model=model, messages=messages, **settings)
