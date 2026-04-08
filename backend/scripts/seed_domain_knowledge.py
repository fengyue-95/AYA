"""Seed domain knowledge docs into Qdrant.

Usage:
  python /Users/fengyue/PycharmProjects/AYA/backend/scripts/seed_domain_knowledge.py
  python /Users/fengyue/PycharmProjects/AYA/backend/scripts/seed_domain_knowledge.py --domain finance
  python /Users/fengyue/PycharmProjects/AYA/backend/scripts/seed_domain_knowledge.py --limit 50

Env:
  QDRANT_URL (required)
  QDRANT_DOMAIN_COLLECTION (default: domain_knowledge)
  QDRANT_COLLECTION (legacy fallback alias)
  QDRANT_DISTANCE (default: Cosine)
  QDRANT_VECTOR_NAME (optional)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = SCRIPT_DIR.parent
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

DATA_PATH = SCRIPT_DIR / "domain_docs.jsonl"
load_dotenv(REPO_ROOT / ".env", override=False)

from service.common.embedding_provider import get_embedding


def _http_json(method: str, url: str, data: Dict[str, Any] | None = None) -> Dict[str, Any]:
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
    info_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"
    return _http_json("GET", info_url)


def _parse_vector_config(info: Dict[str, Any]) -> Tuple[int, str | None, str | None]:
    vectors = (
        info.get("result", {})
        .get("config", {})
        .get("params", {})
        .get("vectors")
    )
    if not vectors:
        raise RuntimeError(f"Qdrant collection config missing vectors: {info}")

    if isinstance(vectors, dict) and "size" in vectors:
        return int(vectors["size"]), vectors.get("distance"), None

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
    create_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"

    dist = distance.strip()
    if dist.lower() == "cosine":
        dist = "Cosine"
    elif dist.lower() == "dot":
        dist = "Dot"
    elif dist.lower() in ("euclid", "euclidean"):
        dist = "Euclid"

    payload_single = {"vectors": {"size": dim, "distance": dist}}
    try:
        _http_json("PUT", create_url, payload_single)
        return dim, dist, None
    except RuntimeError as exc:
        last_err = str(exc)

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


def _qdrant_upsert_batch(
    qdrant_url: str,
    collection: str,
    ids: List[str],
    vectors: List[List[float]],
    payloads: List[Dict[str, Any]],
    vector_name: str | None = None,
) -> None:
    url = f"{qdrant_url.rstrip('/')}/collections/{collection}/points?wait=true"

    # 1) PointsList 结构（新版本常用）
    if vector_name:
        points = [
            {"id": pid, "vector": {vector_name: vec}, "payload": payload}
            for pid, vec, payload in zip(ids, vectors, payloads, strict=True)
        ]
    else:
        points = [
            {"id": pid, "vector": vec, "payload": payload}
            for pid, vec, payload in zip(ids, vectors, payloads, strict=True)
        ]
    body_list = {"points": points}

    try:
        _http_json("PUT", url, body_list)
        return
    except RuntimeError as exc:
        last_err = str(exc)

    if vector_name:
        vectors_batch: Any = {vector_name: vectors}
    else:
        vectors_batch = vectors
    # 2) PointsBatch 结构（部分版本使用 batch 包裹）
    body_batch = {"batch": {"ids": ids, "vectors": vectors_batch, "payloads": payloads}}
    try:
        _http_json("PUT", url, body_batch)
        return
    except RuntimeError as exc:
        raise RuntimeError(
            f"Qdrant upsert failed. PointsList error: {last_err}; Batch error: {exc}"
        ) from exc


def _iter_docs(path: str, domain_filter: str | None = None) -> Iterable[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if domain_filter and obj.get("domain_id") != domain_filter:
                continue
            yield obj


def _stable_id(domain_id: str, text: str) -> str:
    name = f"{domain_id}:{text}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, name))


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed domain knowledge into Qdrant")
    parser.add_argument("--domain", help="Only seed a single domain_id")
    parser.add_argument("--limit", type=int, help="Limit number of docs")
    parser.add_argument("--dry-run", action="store_true", help="Only print stats")
    parser.add_argument("--data", default=DATA_PATH, help="Path to domain_docs.jsonl")
    args = parser.parse_args()

    qdrant_url = os.getenv("QDRANT_URL", "").strip()
    if not qdrant_url:
        raise RuntimeError("QDRANT_URL 未配置")
    # 领域知识写入统一跟运行时检索配置对齐，优先读取专用变量；
    # 同时兼容旧脚本使用的 QDRANT_COLLECTION，避免历史环境直接失效。
    collection = (
        os.getenv("QDRANT_DOMAIN_COLLECTION", "").strip()
        or os.getenv("QDRANT_COLLECTION", "").strip()
        or "domain_knowledge"
    )
    distance = os.getenv("QDRANT_DISTANCE", "Cosine").strip()
    vector_name_env = os.getenv("QDRANT_VECTOR_NAME", "").strip() or None

    docs = []
    for idx, doc in enumerate(_iter_docs(args.data, args.domain)):
        docs.append(doc)
        if args.limit and idx + 1 >= args.limit:
            break

    if not docs:
        raise RuntimeError("没有可写入的文档，请检查数据文件或 domain 过滤条件。")

    first_text = docs[0].get("text", "")
    if not first_text:
        raise RuntimeError("首条文档缺少 text 字段。")

    first_vector = get_embedding(first_text)
    if not first_vector:
        raise RuntimeError("embedding 为空")

    _, _, detected_name = _ensure_qdrant_collection(
        qdrant_url, collection, len(first_vector), distance
    )
    vector_name = vector_name_env or detected_name

    if args.dry_run:
        print(
            f"Dry run: {len(docs)} docs ready for collection '{collection}' (vector_name={vector_name})"
        )
        return

    batch_ids: List[str] = []
    batch_vectors: List[List[float]] = []
    batch_payloads: List[Dict[str, Any]] = []
    batch_size = 64

    def flush_batch() -> None:
        if not batch_ids:
            return
        _qdrant_upsert_batch(
            qdrant_url,
            collection,
            batch_ids,
            batch_vectors,
            batch_payloads,
            vector_name,
        )
        batch_ids.clear()
        batch_vectors.clear()
        batch_payloads.clear()

    for doc in docs:
        text = doc.get("text", "")
        if not text:
            continue
        domain_id = str(doc.get("domain_id", ""))
        point_id = _stable_id(domain_id, text)
        vector = get_embedding(text)
        payload = dict(doc)
        payload["domain_id"] = domain_id
        payload["text"] = text
        batch_ids.append(point_id)
        batch_vectors.append(vector)
        batch_payloads.append(payload)
        if len(batch_ids) >= batch_size:
            flush_batch()

    flush_batch()
    print(f"Upserted {len(docs)} docs into {collection}.")


if __name__ == "__main__":
    main()
