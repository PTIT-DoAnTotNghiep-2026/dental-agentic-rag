"""Gọi LLM để sinh câu hỏi: API ngoài (Gemini, OpenAI, Anthropic, dịch vụ tương thích OpenAI) hoặc mô hình chạy local
(Ollama, LM Studio, vLLM, ... qua giao diện tương thích OpenAI).

Khóa API đọc từ .env: GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY. Mô hình local không cần khóa.
"""
import json
import os
import re
import time

import requests

from .. import settings  # noqa: F401  (nạp .env)

# backend -> (địa chỉ mặc định, biến môi trường chứa khóa)
BACKENDS = {
    "gemini": (None, "GEMINI_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
}
TIMEOUT = 120


class LLMError(Exception):
    pass


class Client:
    """Một hàm `complete(prompt) -> text` cho mọi backend. `ollama` và mọi server local / dịch vụ khác tương thích
    OpenAI (LM Studio, vLLM, OpenRouter, Groq, DeepSeek, ...) dùng chung nhánh "openai", chỉ khác `base_url`."""

    def __init__(self, backend: str, model: str, base_url: str | None = None, temperature: float = 0.7,
                 max_tokens: int = 1024):
        if backend not in BACKENDS:
            raise ValueError(f"backend không hỗ trợ: {backend} (chọn: {', '.join(BACKENDS)})")
        default_url, key_env = BACKENDS[backend]
        self.backend, self.model = backend, model
        self.base_url = (base_url or default_url or "").rstrip("/")
        self.temperature, self.max_tokens = temperature, max_tokens
        self.api_key = os.getenv(key_env) if key_env else None
        if key_env and not self.api_key and not base_url:
            raise LLMError(f"thiếu {key_env} trong .env")
        if backend == "gemini":
            from google import genai
            self._gemini = genai.Client(api_key=self.api_key)

    def complete(self, prompt: str) -> str:
        if self.backend == "gemini":
            return self._complete_gemini(prompt)
        if self.backend == "anthropic":
            return self._complete_anthropic(prompt)
        return self._complete_openai(prompt)

    def _complete_gemini(self, prompt: str) -> str:
        from google.genai import types
        resp = self._gemini.models.generate_content(
            model=self.model, contents=prompt,
            config=types.GenerateContentConfig(temperature=self.temperature, max_output_tokens=self.max_tokens,
                                               response_mime_type="application/json"))
        return resp.text or ""

    def _post(self, url: str, headers: dict, body: dict) -> dict:
        r = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
        return r.json()

    def _complete_openai(self, prompt: str) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = self._post(f"{self.base_url}/chat/completions", headers,
                          {"model": self.model, "temperature": self.temperature, "max_tokens": self.max_tokens,
                           "messages": [{"role": "user", "content": prompt}]})
        return data["choices"][0]["message"]["content"] or ""

    def _complete_anthropic(self, prompt: str) -> str:
        headers = {"x-api-key": self.api_key or "", "anthropic-version": "2023-06-01"}
        data = self._post(f"{self.base_url}/messages", headers,
                          {"model": self.model, "temperature": self.temperature, "max_tokens": self.max_tokens,
                           "messages": [{"role": "user", "content": prompt}]})
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def parse_questions(text: str, n: int) -> list[str]:
    """Lấy danh sách câu hỏi từ câu trả lời của LLM. Chấp nhận `{"questions": [...]}` hoặc `[...]`, kể cả khi bị bọc
    trong ```json ... ``` hay có chữ thừa (mô hình nhỏ chạy local hay mắc). Trả về [] (bỏ qua chunk) hoặc đúng `n` câu;
    sai định dạng thì báo LLMError để thử lại."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)  # mô hình suy luận (Qwen3, DeepSeek-R1, ...)
    data = None
    for start, end in (("{", "}"), ("[", "]")):
        i, j = text.find(start), text.rfind(end)
        if i != -1 and j > i:
            try:
                data = json.loads(text[i:j + 1])
                break
            except json.JSONDecodeError:
                continue
    if isinstance(data, dict):
        data = data.get("questions")
    if not isinstance(data, list):
        raise LLMError(f"không đọc được JSON: {text[:200]!r}")
    qs = [re.sub(r"\s+", " ", str(q)).strip() for q in data]
    qs = [q for q in qs if q]
    if qs and len(qs) != n:
        raise LLMError(f"cần {n} câu, nhận {len(qs)}")
    return qs


def generate(client: Client, prompt: str, n: int, retries: int = 3) -> list[str]:
    """Gọi LLM, thử lại khi lỗi mạng / quá giới hạn tốc độ / sai định dạng (chờ 2, 4, 8 giây...)."""
    last = None
    for attempt in range(retries + 1):
        try:
            return parse_questions(client.complete(prompt), n)
        except Exception as e:  # gồm cả lỗi riêng của google-genai (429, 503, ...)
            last = e
        if attempt < retries:
            time.sleep(2 ** (attempt + 1))
    raise LLMError(str(last))
