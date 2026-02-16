#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Ollama 向量化 + Neo4j 写入与检索 Demo（中文注释版）。

流程：
1) 调用 Ollama embedding 得到向量
2) 写入 Neo4j 节点（label=Text，属性 embedding）
3) 使用向量索引检索（若索引不可用则退化为 Python 侧相似度计算）
"""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Tuple

from dotenv import load_dotenv
from neo4j import GraphDatabase
from neo4j.exceptions import ClientError


def _http_json(method: str, url: str, data: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """发送 HTTP 请求并返回 JSON（仅用标准库）。"""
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
        raise ValueError(f"HTTP {exc.code} error: {detail}") from exc


def _get_ollama_embedding(base_url: str, model: str, text: str) -> List[float]:
    """调用 Ollama /api/embeddings 获取向量。"""
    url = f"{base_url.rstrip('/')}/api/embeddings"
    payload = {"model": model, "prompt": text}
    resp = _http_json("POST", url, payload)
    if "embedding" in resp:
        return resp["embedding"]
    if "data" in resp and resp["data"]:
        return resp["data"][0]["embedding"]
    raise ValueError(f"Unexpected Ollama response: {resp}")


def _ensure_vector_index(
    session,
    index_name: str,
    dim: int,
    distance: str,
) -> None:
    """确保 Neo4j 向量索引存在。"""
    dist = distance.lower()
    if dist == "cosine":
        dist = "cosine"
    elif dist in ("dot", "dotproduct"):
        dist = "dot"
    else:
        dist = "euclidean"

    cypher = (
        "CREATE VECTOR INDEX "
        + index_name
        + " IF NOT EXISTS "
        + "FOR (n:Text) ON (n.embedding) "
        + "OPTIONS {indexConfig: {`vector.dimensions`: $dim, `vector.similarity_function`: $dist}}"
    )
    session.run(cypher, dim=dim, dist=dist).consume()


def _neo4j_upsert(session, node_id: int, text: str, embedding: List[float]) -> None:
    """写入节点（若存在则更新）。"""
    session.run(
        "MERGE (n:Text {id: $id}) "
        "SET n.text = $text, n.embedding = $embedding, n.updated_at = $ts",
        id=node_id,
        text=text,
        embedding=embedding,
        ts=int(time.time()),
    ).consume()


def _neo4j_vector_search(
    session,
    index_name: str,
    embedding: List[float],
    limit: int = 3,
) -> List[Tuple[str, float]]:
    """通过向量索引检索。"""
    cypher = (
        "CALL db.index.vector.queryNodes($index, $k, $vector) "
        "YIELD node, score "
        "RETURN node.text AS text, score "
        "ORDER BY score DESC"
    )
    result = session.run(cypher, index=index_name, k=limit, vector=embedding)
    return [(record["text"], float(record["score"])) for record in result]


def _cosine(a: List[float], b: List[float]) -> float:
    """计算余弦相似度。"""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _fallback_search(session, embedding: List[float], limit: int = 3) -> List[Tuple[str, float]]:
    """没有向量索引时的降级检索：拉取全部节点后本地计算相似度。"""
    rows = session.run("MATCH (n:Text) RETURN n.text AS text, n.embedding AS embedding")
    scored = []
    for row in rows:
        vec = row["embedding"]
        if not vec:
            continue
        score = _cosine(embedding, vec)
        scored.append((row["text"], score))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:limit]


def main() -> None:
    load_dotenv()

    # 读取配置
    ollama_url = os.getenv("OLLAMA_EMBED_BASE_URL")
    ollama_model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")

    neo4j_uri = os.getenv("NEO4J_URI")
    neo4j_user = os.getenv("NEO4J_USERNAME")
    neo4j_password = os.getenv("NEO4J_PASSWORD")
    neo4j_db = os.getenv("NEO4J_DATABASE", "neo4j")
    index_name = os.getenv("NEO4J_VECTOR_INDEX", "text_embedding_index")
    distance = os.getenv("NEO4J_DISTANCE", "cosine")

    if not ollama_url:
        raise ValueError("OLLAMA_EMBED_BASE_URL is not set")
    if not neo4j_uri or not neo4j_user or not neo4j_password:
        raise ValueError("NEO4J_URI/NEO4J_USERNAME/NEO4J_PASSWORD is not set")

    # 准备文本
    text = "这是一个向量化与检索的测试文本。"
    print("输入文本:", text)

    # 1) 文本向量化
    embedding = _get_ollama_embedding(ollama_url, ollama_model, text)
    print("向量维度:", len(embedding))

    # 2) 连接 Neo4j
    driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
    with driver.session(database=neo4j_db) as session:
        # 3) 创建向量索引（若版本不支持会抛错）
        try:
            _ensure_vector_index(session, index_name, len(embedding), distance)
        except ClientError as exc:
            print("向量索引创建失败，降级为本地相似度计算:", exc)

        # 4) 写入节点
        node_id = int(time.time() * 1000)
        _neo4j_upsert(session, node_id, text, embedding)
        print("写入完成, node_id:", node_id)

        # 5) 检索
        try:
            results = _neo4j_vector_search(session, index_name, embedding, limit=3)
            print("向量检索结果:", results)
        except ClientError as exc:
            print("向量检索失败，使用降级检索:", exc)
            results = _fallback_search(session, embedding, limit=3)
            print("降级检索结果:", results)

    driver.close()


if __name__ == "__main__":
    main()
