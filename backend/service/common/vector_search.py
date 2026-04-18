"""向量库检索封装（Qdrant HTTP）。

环境变量：
- QDRANT_URL / QDRANT_COLLECTION（全局匹配）
- QDRANT_DOMAIN_COLLECTION（领域知识库，默认 domain_knowledge）
- QDRANT_API_KEY（可选）
- QDRANT_VECTOR_NAME（可选，命名向量）
- QDRANT_DOMAIN_FIELD（默认 domain_id）
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from backend.algorithm.semantic_pull_router import VectorMatch


@dataclass(frozen=True)
class VectorSearchConfig:
    """向量检索配置快照（统一环境变量读取出口）。"""

    vector_dim: int
    qdrant_url: str
    api_key: str
    vector_name: str | None
    global_collection: str
    domain_collection: str
    memory_collection: str
    domain_field: str
    user_field: str


def _get_vector_search_dim() -> int:
    """读取向量检索维度配置，默认 1024。"""
    raw = str(os.getenv("VECTOR_SEARCH_DIM", "1024")).strip()
    try:
        value = int(raw)
    except Exception:
        return 1024
    return value if value > 0 else 1024


def _load_vector_search_config(global_collection_default: str = "domain") -> VectorSearchConfig:
    """统一读取向量检索相关配置。"""
    return VectorSearchConfig(
        vector_dim=_get_vector_search_dim(),
        qdrant_url=str(os.getenv("QDRANT_URL", "") or "").strip(),
        api_key=str(os.getenv("QDRANT_API_KEY", "") or "").strip(),
        vector_name=str(os.getenv("QDRANT_VECTOR_NAME", "") or "").strip() or None,
        global_collection=str(
            os.getenv("QDRANT_COLLECTION", global_collection_default) or global_collection_default
        ).strip(),
        domain_collection=str(
            os.getenv("QDRANT_DOMAIN_COLLECTION", "domain_knowledge") or "domain_knowledge"
        ).strip(),
        memory_collection=str(
            os.getenv("QDRANT_MEMORY_COLLECTION", "memory") or "memory"
        ).strip(),
        domain_field=str(os.getenv("QDRANT_DOMAIN_FIELD", "domain_id") or "domain_id").strip() or "domain_id",
        user_field=str(os.getenv("QDRANT_USER_FIELD", "user_id") or "user_id").strip() or "user_id",
    )


def _normalize_vector_dim(vector: Sequence[float], target_dim: int | None = None) -> list[float]:
    """将检索向量归一化到配置维度。

    策略：
    - 长度不足：右侧补 0
    - 长度超出：截断到目标长度
    """
    target_dim = target_dim or _get_vector_search_dim()
    values = list(vector or [])
    if not values:
        return values
    if len(values) == target_dim:
        return values
    if len(values) > target_dim:
        return values[:target_dim]
    return values + [0.0] * (target_dim - len(values))


def _build_qdrant_headers(api_key: str) -> dict[str, str]:
    """根据 API Key 构建请求头。"""
    return {"api-key": api_key} if api_key else {}


def _resolve_vector_name(
    *,
    qdrant_url: str,
    collection: str,
    headers: dict[str, str],
    configured_vector_name: str | None,
) -> str | None:
    """解析向量字段名（优先显式配置，缺失时自动探测）。"""
    if configured_vector_name is not None:
        return configured_vector_name
    try:
        return _detect_vector_name(qdrant_url, collection, headers)
    except Exception:
        return None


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


def search_global_match(vector: Sequence[float], collection: str) -> Optional[VectorMatch]:
    """使用 Qdrant 搜索全局最相似向量（Top1）。"""
    config = _load_vector_search_config(global_collection_default=collection)
    vector = _normalize_vector_dim(vector, config.vector_dim)
    # 向量为空时直接返回
    if not vector:
        return None

    # 读取 Qdrant 基本配置（无配置直接降级）
    qdrant_url = config.qdrant_url
    collection_name = config.global_collection
    if not qdrant_url or not collection_name:
        return None

    # 可选 API Key（私有部署或云端会用到）
    headers = _build_qdrant_headers(config.api_key)

    # 获取向量字段名称（如果 Qdrant 使用命名向量）
    vector_name = _resolve_vector_name(
        qdrant_url=qdrant_url,
        collection=collection_name,
        headers=headers,
        configured_vector_name=config.vector_name,
    )

    # 构造搜索用的 vector 字段（命名/非命名两种格式）
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    # Qdrant 搜索接口 URL
    search_url = f"{qdrant_url.rstrip('/')}/collections/{collection_name}/points/search"
    # 搜索 payload：仅取 top1，并携带 payload 便于解析 domain_id
    payload = {
        "vector": vector_field,
        "limit": 1,
        "with_payload": True,
    }

    # 发起 HTTP 搜索请求
    resp = _http_json("POST", search_url, payload, headers=headers)
    # 提取结果列表
    results = resp.get("result") or []
    if not results:
        return None

    # 取 top1 结果
    top = results[0]
    # 相似度分数
    score = top.get("score")
    # 结果 payload（包含业务字段）
    payload_data = top.get("payload") or {}
    # domain_id 字段名可配置，默认 domain_id
    domain_field = config.domain_field
    # 从 payload 里取 domain_id
    domain_id = payload_data.get(domain_field)
    if score is None or domain_id is None:
        return None

    # 返回路由所需的全局匹配结果
    return VectorMatch(score=float(score), domain_id=str(domain_id))


def search_domain_knowledge(
    vector: Sequence[float],
    domain_id: str,
    limit: int = 3,
) -> List[Dict[str, Any]]:
    """在领域知识库中检索 TopK 结果。

    - 强制带 domain_id 过滤，避免跨域污染
    - 返回包含 score/payload 的列表
    """
    config = _load_vector_search_config()
    vector = _normalize_vector_dim(vector, config.vector_dim)
    # 向量为空直接返回，避免无意义请求
    if not vector:
        return []

    # 读取 Qdrant 配置（未配置则直接降级）
    qdrant_url = config.qdrant_url
    collection_name = config.domain_collection
    if not qdrant_url or not collection_name:
        return []

    # 可选 API Key
    headers = _build_qdrant_headers(config.api_key)

    # 处理命名向量（没有显式配置则探测）
    vector_name = _resolve_vector_name(
        qdrant_url=qdrant_url,
        collection=collection_name,
        headers=headers,
        configured_vector_name=config.vector_name,
    )

    # 组装向量字段（命名向量 / 单向量两种格式）
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    domain_field = config.domain_field
    search_url = f"{qdrant_url.rstrip('/')}/collections/{collection_name}/points/search"
    payload = {
        "vector": vector_field,
        "limit": limit,
        "with_payload": True,
        "filter": {
            "must": [
                {
                    "key": domain_field,
                    "match": {"value": domain_id},
                }
            ]
        },
    }

    resp = _http_json("POST", search_url, payload, headers=headers)
    results = resp.get("result") or []
    if not results:
        return []

    docs: List[Dict[str, Any]] = []
    for item in results:
        docs.append(
            {
                "score": item.get("score"),
                "payload": item.get("payload") or {},
            }
        )
    return docs


def search_user_memory(
    vector: Sequence[float],
    domain_id: str,
    user_id: int,
    limit: int = 2,
) -> List[Dict[str, Any]]:
    """在长期记忆库中检索 TopK 结果。

    - 强制带 domain_id + user_id 过滤
    - 返回包含 score/payload 的列表
    """
    config = _load_vector_search_config()
    vector = _normalize_vector_dim(vector, config.vector_dim)
    # 向量为空直接返回
    if not vector:
        return []

    # 读取 Qdrant 配置
    qdrant_url = config.qdrant_url
    collection_name = config.memory_collection
    if not qdrant_url or not collection_name:
        return []

    # 可选 API Key
    headers = _build_qdrant_headers(config.api_key)

    # 处理命名向量
    vector_name = _resolve_vector_name(
        qdrant_url=qdrant_url,
        collection=collection_name,
        headers=headers,
        configured_vector_name=config.vector_name,
    )

    # 组装向量字段
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    domain_field = config.domain_field
    user_field = config.user_field
    search_url = f"{qdrant_url.rstrip('/')}/collections/{collection_name}/points/search"
    payload = {
        "vector": vector_field,
        "limit": limit,
        "with_payload": True,
        "filter": {
            "must": [
                {"key": domain_field, "match": {"value": domain_id}},
                {"key": user_field, "match": {"value": user_id}},
            ]
        },
    }

    resp = _http_json("POST", search_url, payload, headers=headers)
    results = resp.get("result") or []
    if not results:
        return []

    docs: List[Dict[str, Any]] = []
    for item in results:
        docs.append(
            {
                "score": item.get("score"),
                "payload": item.get("payload") or {},
            }
        )
    return docs


def upsert_user_memory(
    vector: Sequence[float],
    domain_id: str,
    user_id: int,
    payload: Dict[str, Any] | None = None,
    point_id: str | None = None,
) -> None:
    """向长期记忆库写入一条向量（assistant/user 都可用）。

    - 强制补齐 domain_id / user_id 字段
    - 支持命名向量与单向量两种格式
    - 兼容 PointsList/PointsBatch 写入格式
    """
    config = _load_vector_search_config()
    vector = _normalize_vector_dim(vector, config.vector_dim)
    if not vector:
        return

    qdrant_url = config.qdrant_url
    collection_name = config.memory_collection
    if not qdrant_url or not collection_name:
        return

    headers = _build_qdrant_headers(config.api_key)

    vector_name = _resolve_vector_name(
        qdrant_url=qdrant_url,
        collection=collection_name,
        headers=headers,
        configured_vector_name=config.vector_name,
    )

    domain_field = config.domain_field
    user_field = config.user_field

    merged_payload = dict(payload or {})
    merged_payload[domain_field] = domain_id
    merged_payload[user_field] = user_id

    point_id = point_id or uuid.uuid4().hex
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    url = f"{qdrant_url.rstrip('/')}/collections/{collection_name}/points?wait=true"

    body_list = {
        "points": [
            {
                "id": point_id,
                "vector": vector_field,
                "payload": merged_payload,
            }
        ]
    }

    if vector_name:
        vectors_batch: Any = {vector_name: [vector]}
    else:
        vectors_batch = [vector]
    body_batch = {
        "ids": [point_id],
        "vectors": vectors_batch,
        "payloads": [merged_payload],
    }

    try:
        _http_json("PUT", url, body_list, headers=headers)
        return
    except RuntimeError as exc:
        msg = str(exc)
        if "missing field `ids`" not in msg:
            raise

    _http_json("PUT", url, body_batch, headers=headers)
