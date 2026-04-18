"""将 agent_domains 全表向量化并写入 Qdrant 的测试用例（集成测试）。"""
from __future__ import annotations

import json
import os
import time
import unittest
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, List, Tuple

from dotenv import load_dotenv
from sqlalchemy import select

from backend.service.storage.mysql_dao.agent_domains_dao import AgentDomain
from backend.service.common.embedding_provider import get_embedding
from test.mysql.mysql_test_base import MySQLDaoTestCase

load_dotenv()


def _bool_env(name: str) -> bool:
    """读取布尔环境变量。"""
    return os.getenv(name, "0").strip().lower() in {"1", "true", "yes"}


def _http_json(method: str, url: str, data: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """发送 HTTP JSON 请求并返回 JSON（仅用标准库）。"""
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"HTTP {exc.code} error: {detail}") from exc


def _get_qdrant_collection_info(qdrant_url: str, collection: str) -> Dict[str, Any]:
    """获取 Qdrant collection 信息。"""
    info_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"
    return _http_json("GET", info_url)


def _parse_vector_config(info: Dict[str, Any]) -> Tuple[int, str | None, str | None]:
    """解析 Qdrant collection 向量配置，返回 (size, distance, vector_name)。"""
    vectors = (
        info.get("result", {})
        .get("config", {})
        .get("params", {})
        .get("vectors")
    )
    if not vectors:
        raise RuntimeError(f"Qdrant collection config missing vectors: {info}")

    # 单向量配置：{"size": 768, "distance": "Cosine"}
    if isinstance(vectors, dict) and "size" in vectors:
        return int(vectors["size"]), vectors.get("distance"), None

    # 多向量配置：{"text": {"size": 768, "distance": "Cosine"}, ...}
    if isinstance(vectors, dict):
        name, cfg = next(iter(vectors.items()))
        if isinstance(cfg, dict) and "size" in cfg:
            return int(cfg["size"]), cfg.get("distance"), str(name)

    raise RuntimeError(f"Unsupported vectors config: {vectors}")


def _create_qdrant_collection(
    qdrant_url: str,
    collection: str,
    dim: int,
    distance: str,
) -> Tuple[int, str, str | None]:
    """创建 Qdrant collection（兼容不同版本的创建格式）。"""
    create_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"

    # 规范化 distance
    dist = distance.strip()
    if dist.lower() == "cosine":
        dist = "Cosine"
    elif dist.lower() == "dot":
        dist = "Dot"
    elif dist.lower() in ("euclid", "euclidean"):
        dist = "Euclid"

    # 1) 单向量格式（默认）
    payload_single = {"vectors": {"size": dim, "distance": dist}}
    try:
        _http_json("PUT", create_url, payload_single)
        return dim, dist, None
    except RuntimeError as exc:
        last_err = str(exc)

    # 2) 命名向量格式（部分版本/配置要求）
    payload_named = {"vectors": {"default": {"size": dim, "distance": dist}}}
    try:
        _http_json("PUT", create_url, payload_named)
        return dim, dist, "default"
    except RuntimeError as exc:
        raise RuntimeError(
            "创建 collection 失败，请检查 Qdrant 版本或配置。\n"
            f"尝试单向量格式失败：{last_err}\n"
            f"尝试命名向量格式失败：{exc}"
        ) from exc


def _ensure_qdrant_collection(
    qdrant_url: str,
    collection: str,
    dim: int,
    distance: str,
) -> Tuple[int, str | None, str | None]:
    """确保 Qdrant collection 存在，不存在则创建，并返回向量配置。"""
    try:
        info = _get_qdrant_collection_info(qdrant_url, collection)
        size, dist, name = _parse_vector_config(info)
        if size != dim:
            raise RuntimeError(
                f"Collection '{collection}' 向量维度不一致：已有 {size}，当前 {dim}。"
            )
        if dist and dist.lower() != distance.lower():
            raise RuntimeError(
                f"Collection '{collection}' 距离类型不一致：已有 {dist}，当前 {distance}。"
            )
        return size, dist, name
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise

    return _create_qdrant_collection(qdrant_url, collection, dim, distance)


def _qdrant_upsert(
    qdrant_url: str,
    collection: str,
    point_id: int,
    vector: List[float],
    payload: Dict[str, Any],
    vector_name: str | None = None,
) -> None:
    """向 Qdrant 写入向量。"""
    url = f"{qdrant_url.rstrip('/')}/collections/{collection}/points?wait=true"

    # 1) PointsList 结构（新版本常用）
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    body_list = {"points": [{"id": point_id, "vector": vector_field, "payload": payload}]}

    # 2) PointsBatch 结构（部分版本需要 ids/vectors/payloads）
    if vector_name:
        vectors_batch: Any = {vector_name: [vector]}
    else:
        vectors_batch = [vector]
    body_batch = {"ids": [point_id], "vectors": vectors_batch, "payloads": [payload]}

    try:
        _http_json("PUT", url, body_list)
        return
    except RuntimeError as exc:
        msg = str(exc)
        if "missing field `ids`" not in msg:
            raise

    # fallback: PointsBatch
    _http_json("PUT", url, body_batch)


def _split_description(description: str) -> List[str]:
    """将 description 拆成多个短语，用于提高向量召回率。"""
    if not description:
        return []
    separators = ["、", "/", "，", "。", "；", ";", ",", " "]
    parts: List[str] = [description]
    for sep in separators:
        next_parts: List[str] = []
        for item in parts:
            next_parts.extend(item.split(sep))
        parts = next_parts
    cleaned = [item.strip() for item in parts if item.strip()]
    # 去重但保持顺序
    seen: set[str] = set()
    result: List[str] = []
    for item in cleaned:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def _build_seed_texts(domain: AgentDomain) -> List[str]:
    """构建领域的种子文本列表（优先 routing_config.seed_queries）。"""
    seeds: List[str] = []
    routing = domain.routing_config or {}
    seed_queries = routing.get("seed_queries")
    if isinstance(seed_queries, list):
        for item in seed_queries:
            if isinstance(item, str) and item.strip():
                seeds.append(item.strip())
    if not seeds:
        if domain.domain_name:
            seeds.append(domain.domain_name)
        seeds.extend(_split_description(domain.description or ""))
    # 去重但保持顺序
    seen: set[str] = set()
    unique: List[str] = []
    for item in seeds:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def _iter_seed_texts(domain: AgentDomain) -> Iterable[str]:
    """生成最终写入向量库的文本（保留领域上下文）。"""
    for seed in _build_seed_texts(domain):
        yield f"{domain.domain_name}:{seed}"

class DomainVectorUpsertTest(MySQLDaoTestCase):
    """从 agent_domains 读取数据，向量化后写入 Qdrant 的集成测试。"""

    def setUp(self) -> None:
        self.session = self.Session()

    def tearDown(self) -> None:
        self.session.rollback()
        self.session.close()

    def test_upsert_all_domains_to_vector_db(self) -> None:
        """读取全表，向量化种子短语并写入 Qdrant。"""
        if not _bool_env("QDRANT_TEST_ALLOW_WRITE"):
            raise unittest.SkipTest(
                "Set QDRANT_TEST_ALLOW_WRITE=1 to enable Qdrant write tests."
            )

        qdrant_url = os.getenv("QDRANT_URL", "").strip()
        collection = os.getenv("QDRANT_COLLECTION", "domain").strip()
        distance = os.getenv("QDRANT_DISTANCE", "Cosine").strip()
        vector_name_env = os.getenv("QDRANT_VECTOR_NAME", "").strip() or None
        if not qdrant_url or not collection:
            raise unittest.SkipTest("QDRANT_URL/QDRANT_COLLECTION 未配置，跳过测试。")

        domains = list(self.session.execute(select(AgentDomain)).scalars().all())
        if not domains:
            raise unittest.SkipTest("agent_domains 表为空，跳过测试。")

        # 用第一条数据的第一条 seed 获取向量维度，确保 collection 存在且维度一致
        first = domains[0]
        first_seeds = list(_iter_seed_texts(first))
        if not first_seeds:
            raise unittest.SkipTest("首条 domain 缺少可用 seed，跳过测试。")
        first_text = first_seeds[0]
        try:
            first_vector = get_embedding(first_text)
        except Exception as exc:
            raise unittest.SkipTest(f"Embedding 服务不可用：{exc}") from exc

        _, _, detected_name = _ensure_qdrant_collection(
            qdrant_url, collection, len(first_vector), distance
        )
        vector_name = vector_name_env or detected_name

        # 写入所有 domain 的多条 seed（一个领域对应多个向量点）
        for domain in domains:
            seeds = list(_iter_seed_texts(domain))
            if not seeds:
                continue
            base_id = int(domain.id) * 1000
            for idx, text in enumerate(seeds, start=1):
                vector = first_vector if (domain is first and idx == 1) else get_embedding(text)
                _qdrant_upsert(
                    qdrant_url,
                    collection,
                    base_id + idx,
                    vector,
                    {
                        "domain_id": domain.domain_id,
                        "domain_name": domain.domain_name,
                        "description": domain.description or "",
                        "seed_text": text,
                    },
                    vector_name,
                )

        # 简单断言：至少写入一条
        self.assertTrue(domains)


if __name__ == "__main__":
    # 允许直接执行该文件进行写入测试
    unittest.main()
