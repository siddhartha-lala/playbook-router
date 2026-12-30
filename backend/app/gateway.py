"""The only module that talks to model providers (Gemini free tier + NVIDIA NIM)."""
import os
from functools import lru_cache

from openai import OpenAI

from . import costs

PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
}


@lru_cache
def client(provider: str = "gemini") -> OpenAI:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    base_url, env_var = PROVIDERS[provider]
    return OpenAI(base_url=base_url, api_key=os.environ[env_var], timeout=60, max_retries=0)


class Gateway:
    def complete(self, model: str, messages: list[dict], **settings):
        provider = costs.provider_for_model(model)
        return client(provider).chat.completions.create(model=model, messages=messages, **settings)
