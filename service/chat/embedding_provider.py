"""Embedding 提供方封装。

优先级：
1) 若显式指定 CHAT_EMBEDDING_PROVIDER=ollama，则使用 Ollama /api/embeddings。
2) 若显式指定 CHAT_EMBEDDING_PROVIDER=openai，则使用 OpenAI 兼容接口。
3) 自动选择：若设置了 OLLAMA_EMBED_BASE_URL，则优先 Ollama，否则使用 OpenAI。

异常由调用方处理（通常回退到 hashing embedding）。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List

from openai import OpenAI


def _http_json(method: str, url: str, data: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """使用标准库发送 HTTP JSON 请求。"""
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"HTTP {exc.code} error: {detail}") from exc


def _ollama_embedding(base_url: str, model: str, text: str) -> List[float]:
    """调用 Ollama /api/embeddings 获取向量。"""
    url = f"{base_url.rstrip('/')}/api/embeddings"
    payload = {"model": model, "prompt": text}
    resp = _http_json("POST", url, payload)
    if "embedding" in resp:
        return resp["embedding"]
    if "data" in resp and resp["data"]:
        return resp["data"][0]["embedding"]
    raise RuntimeError(f"Unexpected Ollama response: {resp}")


def _openai_embedding(base_url: str, api_key: str, model: str, text: str) -> List[float]:
    """调用 OpenAI 兼容 Embedding 接口。"""
    client = OpenAI(api_key=api_key, base_url=base_url)
    resp = client.embeddings.create(model=model, input=text)
    if not resp.data:
        raise RuntimeError("OpenAI embeddings response is empty")
    return resp.data[0].embedding


def get_embedding(text: str) -> List[float]:
    """获取输入文本的 embedding 向量。

    环境变量：
    - CHAT_EMBEDDING_PROVIDER: "ollama" | "openai"（可选）
    - OLLAMA_EMBED_BASE_URL / OLLAMA_EMBED_MODEL
    - EMBEDDING_BASE_URL / EMBEDDING_API_KEY / EMBEDDING_MODEL
    - OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_EMBEDDING_MODEL
    """
    provider = os.getenv("CHAT_EMBEDDING_PROVIDER", "").strip().lower()

    ollama_url = os.getenv("OLLAMA_EMBED_BASE_URL", "").strip()
    ollama_model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")

    openai_base_url = os.getenv("EMBEDDING_BASE_URL", "").strip()
    if not openai_base_url:
        openai_base_url = os.getenv("OPENAI_BASE_URL", "https://api.gpt.ge/v1/").strip()
    openai_api_key = os.getenv("EMBEDDING_API_KEY", "").strip()
    if not openai_api_key:
        openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model = os.getenv("EMBEDDING_MODEL", "").strip()
    if not openai_model:
        openai_model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small").strip()

    if provider == "ollama" or (not provider and ollama_url):
        if not ollama_url:
            raise RuntimeError("OLLAMA_EMBED_BASE_URL 未配置")
        return _ollama_embedding(ollama_url, ollama_model, text)

    if provider == "openai" or not provider:
        if not openai_api_key:
            raise RuntimeError("OPENAI_API_KEY/EMBEDDING_API_KEY 未配置")
        return _openai_embedding(openai_base_url, openai_api_key, openai_model, text)

    raise RuntimeError(f"未知 embedding provider: {provider}")
