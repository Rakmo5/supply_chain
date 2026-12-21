"""Swappable LLMProvider implementations via httpx (Ollama, Groq/OpenAI-compat, Gemini)."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
from pydantic import BaseModel


class OpenAICompatLLMProvider:
    """Works with Ollama (/v1), Groq, OpenAI, vLLM, and LM Studio."""

    def __init__(self, base_url: str, api_key: str, model_name: str, timeout_s: float = 45.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self._timeout = timeout_s

    async def generate_structured(self, prompt: str, response_model: type[BaseModel]) -> BaseModel:
        schema_json = json.dumps(response_model.model_json_schema(), indent=2)
        system_msg = (
            "You extract or summarize structured JSON strictly matching this JSON Schema. "
            f"Return ONLY valid JSON.\nSchema:\n{schema_json}"
        )
        payload: dict[str, Any] = {
            "model": self.model_name,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        return response_model.model_validate_json(content)


class GeminiLLMProvider:
    """Google Gemini REST JSON-mode provider."""

    def __init__(self, api_key: str, model_name: str = "gemini-2.0-flash", timeout_s: float = 45.0) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self._timeout = timeout_s

    async def generate_structured(self, prompt: str, response_model: type[BaseModel]) -> BaseModel:
        schema_json = json.dumps(response_model.model_json_schema(), indent=2)
        full_prompt = f"Return ONLY valid JSON matching:\n{schema_json}\n\nInput:\n{prompt}"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(url, params={"key": self.api_key}, json=payload)
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return response_model.model_validate_json(text)


def build_llm_provider_from_env() -> OpenAICompatLLMProvider | GeminiLLMProvider | None:
    """Instantiate configured LLMProvider when credentials/endpoints are enabled."""
    provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    if not provider or provider == "none":
        return None
    model = os.getenv("LLM_MODEL", "qwen2.5-vl:7b")

    if provider == "ollama" and os.getenv("OLLAMA_ENABLED", "false").lower() == "true":
        return OpenAICompatLLMProvider(
            base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
            api_key="ollama",
            model_name=model,
        )
    if provider == "groq" and (key := os.getenv("GROQ_API_KEY")):
        return OpenAICompatLLMProvider(
            base_url="https://api.groq.com/openai/v1",
            api_key=key,
            model_name=os.getenv("LLM_MODEL", "llama-3.3-70b-versatile"),
        )
    if provider == "openai" and (key := os.getenv("OPENAI_API_KEY")):
        return OpenAICompatLLMProvider(
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            api_key=key,
            model_name=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        )
    if provider == "gemini" and (key := os.getenv("GEMINI_API_KEY")):
        return GeminiLLMProvider(api_key=key, model_name=os.getenv("LLM_MODEL", "gemini-2.0-flash"))
    return None
