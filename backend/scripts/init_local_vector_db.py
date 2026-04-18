#!/usr/bin/env python3
"""Initialize local Qdrant collections and seed local vector data."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from dotenv import load_dotenv
from sqlalchemy import select

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

load_dotenv(REPO_ROOT / ".env", override=False)

from backend.service.common.embedding_provider import get_embedding
from backend.service.storage.mysql_dao.agent_domains_dao import AgentDomain
from backend.service.storage.mysql_dao.db import session_scope


def _http_json(
    method: str,
    url: str,
    data: Dict[str, Any] | None = None,
    headers: Dict[str, str] | None = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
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


def _qdrant_headers() -> Dict[str, str]:
    api_key = os.getenv("QDRANT_API_KEY", "").strip()
    return {"api-key": api_key} if api_key else {}


def _normalize_distance(distance: str) -> str:
    dist = distance.strip()
    if dist.lower() == "cosine":
        return "Cosine"
    if dist.lower() == "dot":
        return "Dot"
    if dist.lower() in {"euclid", "euclidean"}:
        return "Euclid"
    return dist


def _get_qdrant_collection_info(
    qdrant_url: str,
    collection: str,
    headers: Dict[str, str],
) -> Dict[str, Any]:
    info_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"
    return _http_json("GET", info_url, headers=headers)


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
    headers: Dict[str, str],
    vector_name: str | None,
) -> Tuple[int, str, str | None]:
    create_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"
    dist = _normalize_distance(distance)

    if vector_name:
        payload_named = {"vectors": {vector_name: {"size": dim, "distance": dist}}}
        _http_json("PUT", create_url, payload_named, headers=headers)
        return dim, dist, vector_name

    payload_single = {"vectors": {"size": dim, "distance": dist}}
    try:
        _http_json("PUT", create_url, payload_single, headers=headers)
        return dim, dist, None
    except RuntimeError as exc:
        last_err = str(exc)

    payload_named = {"vectors": {"default": {"size": dim, "distance": dist}}}
    try:
        _http_json("PUT", create_url, payload_named, headers=headers)
        return dim, dist, "default"
    except RuntimeError as exc:
        raise RuntimeError(
            "Failed to create Qdrant collection.\n"
            f"Single-vector attempt failed: {last_err}\n"
            f"Named-vector attempt failed: {exc}"
        ) from exc


def _ensure_qdrant_collection(
    qdrant_url: str,
    collection: str,
    dim: int,
    distance: str,
    headers: Dict[str, str],
    vector_name: str | None,
) -> Tuple[int, str | None, str | None]:
    try:
        info = _get_qdrant_collection_info(qdrant_url, collection, headers)
        size, dist, detected_name = _parse_vector_config(info)
        if size != dim:
            raise RuntimeError(
                f"Collection '{collection}' vector size mismatch: existing={size}, current={dim}."
            )
        if dist and dist.lower() != distance.lower():
            raise RuntimeError(
                f"Collection '{collection}' distance mismatch: existing={dist}, current={distance}."
            )
        if vector_name and detected_name != vector_name:
            raise RuntimeError(
                f"Collection '{collection}' vector name mismatch: existing={detected_name}, configured={vector_name}."
            )
        return size, dist, detected_name
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise

    return _create_qdrant_collection(
        qdrant_url=qdrant_url,
        collection=collection,
        dim=dim,
        distance=distance,
        headers=headers,
        vector_name=vector_name,
    )


def _qdrant_upsert_batch(
    qdrant_url: str,
    collection: str,
    ids: List[str],
    vectors: List[List[float]],
    payloads: List[Dict[str, Any]],
    headers: Dict[str, str],
    vector_name: str | None = None,
) -> None:
    url = f"{qdrant_url.rstrip('/')}/collections/{collection}/points?wait=true"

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
        _http_json("PUT", url, body_list, headers=headers)
        return
    except RuntimeError as exc:
        last_err = str(exc)

    if vector_name:
        vectors_batch: Any = {vector_name: vectors}
    else:
        vectors_batch = vectors
    body_batch = {"batch": {"ids": ids, "vectors": vectors_batch, "payloads": payloads}}
    try:
        _http_json("PUT", url, body_batch, headers=headers)
        return
    except RuntimeError as exc:
        raise RuntimeError(
            f"Qdrant upsert failed. PointsList error: {last_err}; Batch error: {exc}"
        ) from exc


def _split_description(description: str) -> List[str]:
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
    seen: set[str] = set()
    result: List[str] = []
    for item in cleaned:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def _build_seed_texts(domain: AgentDomain) -> List[str]:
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

    seen: set[str] = set()
    unique: List[str] = []
    for item in seeds:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def _iter_domain_seed_rows(domains: Sequence[AgentDomain]) -> Iterable[Tuple[str, Dict[str, Any]]]:
    for domain in domains:
        for seed in _build_seed_texts(domain):
            text = f"{domain.domain_name}:{seed}"
            payload = {
                "domain_id": domain.domain_id,
                "domain_name": domain.domain_name,
                "description": domain.description or "",
                "seed_text": text,
            }
            yield text, payload


def _stable_id(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, ":".join(parts)))


def _load_active_domains(domain_filter: str | None) -> List[AgentDomain]:
    with session_scope() as session:
        stmt = (
            select(AgentDomain)
            .where(AgentDomain.is_active.is_(True))
            .order_by(AgentDomain.priority.desc(), AgentDomain.id.asc())
        )
        if domain_filter:
            stmt = stmt.where(AgentDomain.domain_id == domain_filter)
        return list(session.execute(stmt).scalars().all())


def _ensure_vector_dim_matches_runtime(detected_dim: int) -> None:
    raw = os.getenv("VECTOR_SEARCH_DIM", "").strip()
    if not raw:
        print(
            f"[warn] VECTOR_SEARCH_DIM is unset. Runtime defaults to 768; set it to {detected_dim} to avoid mismatches."
        )
        return
    try:
        configured_dim = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"VECTOR_SEARCH_DIM must be an integer, got: {raw}") from exc
    if configured_dim != detected_dim:
        raise RuntimeError(
            f"VECTOR_SEARCH_DIM={configured_dim} does not match detected embedding dim={detected_dim}. "
            "Update .env before initializing the vector DB."
        )


def _seed_domain_routes(
    *,
    qdrant_url: str,
    collection: str,
    headers: Dict[str, str],
    vector_name: str | None,
    domain_filter: str | None,
) -> int:
    domains = _load_active_domains(domain_filter)
    if not domains:
        raise RuntimeError("No active rows found in agent_domains.")

    batch_ids: List[str] = []
    batch_vectors: List[List[float]] = []
    batch_payloads: List[Dict[str, Any]] = []
    total = 0

    for text, payload in _iter_domain_seed_rows(domains):
        vector = get_embedding(text)
        if not vector:
            raise RuntimeError(f"Embedding returned empty vector for domain seed: {text}")
        batch_ids.append(_stable_id("domain", payload["domain_id"], text))
        batch_vectors.append(vector)
        batch_payloads.append(payload)
        total += 1
        if len(batch_ids) >= 64:
            _qdrant_upsert_batch(
                qdrant_url,
                collection,
                batch_ids,
                batch_vectors,
                batch_payloads,
                headers,
                vector_name,
            )
            batch_ids.clear()
            batch_vectors.clear()
            batch_payloads.clear()

    if batch_ids:
        _qdrant_upsert_batch(
            qdrant_url,
            collection,
            batch_ids,
            batch_vectors,
            batch_payloads,
            headers,
            vector_name,
        )
    return total


def _run_domain_knowledge_seed(domain_filter: str | None, limit: int | None) -> None:
    command = [sys.executable, str(SCRIPT_DIR / "seed_domain_knowledge.py")]
    if domain_filter:
        command.extend(["--domain", domain_filter])
    if limit is not None:
        command.extend(["--limit", str(limit)])
    subprocess.run(command, check=True, cwd=str(REPO_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize local Qdrant collections for AYA")
    parser.add_argument("--domain", help="Only seed a single domain_id")
    parser.add_argument("--limit", type=int, help="Limit domain knowledge docs")
    parser.add_argument(
        "--skip-domain-routes",
        action="store_true",
        help="Skip seeding the global domain routing collection from MySQL",
    )
    parser.add_argument(
        "--skip-domain-knowledge",
        action="store_true",
        help="Skip seeding domain knowledge docs from domain_docs.jsonl",
    )
    parser.add_argument(
        "--skip-memory",
        action="store_true",
        help="Skip ensuring the memory collection",
    )
    parser.add_argument(
        "--probe-text",
        default="AYA vector DB initialization probe",
        help="Text used to detect the embedding dimension",
    )
    args = parser.parse_args()

    qdrant_url = os.getenv("QDRANT_URL", "").strip()
    if not qdrant_url:
        raise RuntimeError("QDRANT_URL is not configured.")

    distance = os.getenv("QDRANT_DISTANCE", "Cosine").strip() or "Cosine"
    vector_name = os.getenv("QDRANT_VECTOR_NAME", "").strip() or None
    global_collection = os.getenv("QDRANT_COLLECTION", "domain").strip() or "domain"
    knowledge_collection = (
        os.getenv("QDRANT_DOMAIN_COLLECTION", "domain_knowledge").strip() or "domain_knowledge"
    )
    memory_collection = os.getenv("QDRANT_MEMORY_COLLECTION", "memory").strip() or "memory"
    headers = _qdrant_headers()

    print("[step] detecting embedding dimension")
    probe_vector = get_embedding(args.probe_text)
    if not probe_vector:
        raise RuntimeError("Embedding probe returned an empty vector.")
    detected_dim = len(probe_vector)
    _ensure_vector_dim_matches_runtime(detected_dim)
    print(f"[ok] detected embedding dim={detected_dim}")

    print("[step] ensuring Qdrant collections")
    _ensure_qdrant_collection(
        qdrant_url,
        global_collection,
        detected_dim,
        distance,
        headers,
        vector_name,
    )
    _ensure_qdrant_collection(
        qdrant_url,
        knowledge_collection,
        detected_dim,
        distance,
        headers,
        vector_name,
    )
    if not args.skip_memory:
        _ensure_qdrant_collection(
            qdrant_url,
            memory_collection,
            detected_dim,
            distance,
            headers,
            vector_name,
        )
    print(
        "[ok] collections ready:",
        ", ".join(
            name
            for name in [global_collection, knowledge_collection, None if args.skip_memory else memory_collection]
            if name
        ),
    )

    if not args.skip_domain_routes:
        print("[step] seeding global domain routes from MySQL")
        seeded = _seed_domain_routes(
            qdrant_url=qdrant_url,
            collection=global_collection,
            headers=headers,
            vector_name=vector_name,
            domain_filter=args.domain,
        )
        print(f"[ok] upserted {seeded} route vectors into {global_collection}")

    if not args.skip_domain_knowledge:
        print("[step] seeding domain knowledge docs")
        _run_domain_knowledge_seed(args.domain, args.limit)
        print(f"[ok] seeded domain knowledge into {knowledge_collection}")

    print("[done] local vector DB initialization finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
