"""向量库检索封装（Qdrant HTTP）。

环境变量：
- QDRANT_URL / QDRANT_COLLECTION（必须）
- QDRANT_API_KEY（可选）
- QDRANT_VECTOR_NAME（可选，命名向量）
- QDRANT_DOMAIN_FIELD（默认 domain_id）
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

from algorithm.semantic_pull_router import VectorMatch


def _http_json(
    method: str,
    url: str,
    data: Dict[str, Any] | None = None,
    headers: Dict[str, str] | None = None,
    timeout: int = 15,
) -> Dict[str, Any]:
    """使用标准库发送 HTTP JSON 请求。"""
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    if headers:
        for key, value in headers.items():
            req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"HTTP {exc.code} error: {detail}") from exc


def _detect_vector_name(qdrant_url: str, collection: str, headers: Dict[str, str]) -> str | None:
    """检测 Qdrant collection 的向量字段名（None 表示单向量）。"""
    info_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"
    info = _http_json("GET", info_url, headers=headers)
    vectors = (
        info.get("result", {})
        .get("config", {})
        .get("params", {})
        .get("vectors")
    )
    if not vectors:
        return None

    # 单向量格式：{"size": 768, "distance": "Cosine"}
    if isinstance(vectors, dict) and "size" in vectors:
        return None

    # 多向量格式：{"text": {"size": 768, "distance": "Cosine"}, ...}
    if isinstance(vectors, dict):
        name, cfg = next(iter(vectors.items()))
        if isinstance(cfg, dict) and "size" in cfg:
            return str(name)

    return None


def search_global_match(vector: Sequence[float]) -> Optional[VectorMatch]:
    """使用 Qdrant 搜索全局最相似向量（Top1）。"""
    if not vector:
        return None

    qdrant_url = os.getenv("QDRANT_URL", "").strip()
    collection = os.getenv("QDRANT_COLLECTION", "").strip()
    if not qdrant_url or not collection:
        return None

    api_key = os.getenv("QDRANT_API_KEY", "").strip()
    headers = {"api-key": api_key} if api_key else {}

    vector_name = os.getenv("QDRANT_VECTOR_NAME", "").strip() or None
    if vector_name is None:
        try:
            vector_name = _detect_vector_name(qdrant_url, collection, headers)
        except Exception:
            vector_name = None

    vector_field: Any = vector if not vector_name else {vector_name: vector}
    search_url = f"{qdrant_url.rstrip('/')}/collections/{collection}/points/search"
    payload = {
        "vector": vector_field,
        "limit": 1,
        "with_payload": True,
    }

    resp = _http_json("POST", search_url, payload, headers=headers)
    results = resp.get("result") or []
    if not results:
        return None

    top = results[0]
    score = top.get("score")
    payload_data = top.get("payload") or {}
    domain_field = os.getenv("QDRANT_DOMAIN_FIELD", "domain_id").strip() or "domain_id"
    domain_id = payload_data.get(domain_field)
    if score is None or domain_id is None:
        return None

    return VectorMatch(score=float(score), domain_id=str(domain_id))
