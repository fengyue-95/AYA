"""Check connectivity for Langfuse, Qdrant, Ollama, and embedding.

Usage:
  uv run python backend/scripts/check_runtime_integrations.py
  uv run python backend/scripts/check_runtime_integrations.py --text "hello world"

This script loads the repository root `.env` and validates the current runtime
integration settings with read-only checks as much as possible.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = SCRIPT_DIR.parent
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

load_dotenv(REPO_ROOT / ".env", override=False)

from langfuse import Langfuse

from backend.service.common.embedding_provider import get_embedding
from backend.service.common.langchain_factory import build_embeddings_from_env


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str
    elapsed_ms: int


def _clean(value: str | None) -> str:
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1].strip()
    return text


def _truthy(value: str | None, default: bool = False) -> bool:
    text = _clean(value).lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _mask_secret(value: str | None) -> str:
    text = _clean(value)
    if not text:
        return "(empty)"
    if len(text) <= 8:
        return "*" * len(text)
    return f"{text[:4]}...{text[-4:]}"


def _http_json(
    method: str,
    url: str,
    data: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 10,
) -> dict[str, Any]:
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc


def _http_status(url: str, timeout: int = 10) -> tuple[int, str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200)), resp.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)
        return exc.code, detail
    except urllib.error.URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc


def _time_check(name: str, func) -> CheckResult:
    started = time.perf_counter()
    try:
        detail = func()
        return CheckResult(
            name=name,
            ok=True,
            detail=str(detail).strip() or "ok",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
    except Exception as exc:
        return CheckResult(
            name=name,
            ok=False,
            detail=str(exc).strip() or repr(exc),
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )


def _langfuse_host() -> str:
    return _clean(os.getenv("LANGFUSE_BASE_URL")) or _clean(os.getenv("LANGFUSE_HOST"))


def _ollama_base_url() -> str:
    return _clean(os.getenv("OLLAMA_EMBED_BASE_URL"))


def _qdrant_headers() -> dict[str, str]:
    api_key = _clean(os.getenv("QDRANT_API_KEY"))
    return {"api-key": api_key} if api_key else {}


def _candidate_ollama_tag_urls(base_url: str) -> list[str]:
    parsed = urllib.parse.urlsplit(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    path_base = parsed.path.rstrip("/")
    candidates = [f"{origin}/api/tags"]
    if path_base:
        candidates.append(f"{origin}{path_base}/api/tags")
    deduped: list[str] = []
    for item in candidates:
        if item not in deduped:
            deduped.append(item)
    return deduped


def _extract_qdrant_vector_info(info: dict[str, Any]) -> tuple[int | None, str | None, str | None]:
    vectors = (
        info.get("result", {})
        .get("config", {})
        .get("params", {})
        .get("vectors")
    )
    if not vectors:
        return None, None, None
    if isinstance(vectors, dict) and "size" in vectors:
        return int(vectors["size"]), str(vectors.get("distance") or ""), None
    if isinstance(vectors, dict):
        for name, cfg in vectors.items():
            if isinstance(cfg, dict) and "size" in cfg:
                return int(cfg["size"]), str(cfg.get("distance") or ""), str(name)
    return None, None, None


def _check_langfuse(timeout: int) -> str:
    enabled = _truthy(os.getenv("LANGFUSE_ENABLED"), default=True)
    public_key = _clean(os.getenv("LANGFUSE_PUBLIC_KEY"))
    secret_key = _clean(os.getenv("LANGFUSE_SECRET_KEY"))
    host = _langfuse_host()
    if not enabled:
        raise RuntimeError("LANGFUSE_ENABLED=0")
    if not public_key or not secret_key or not host:
        raise RuntimeError("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_BASE_URL 缺失")
    client = Langfuse(public_key=public_key, secret_key=secret_key, host=host, timeout=timeout)
    if not client.auth_check():
        raise RuntimeError("auth_check returned False")
    return f"auth ok, host={host}"


def _check_ollama(timeout: int) -> str:
    base_url = _ollama_base_url()
    model = _clean(os.getenv("OLLAMA_EMBED_MODEL")) or "nomic-embed-text:latest"
    if not base_url:
        raise RuntimeError("OLLAMA_EMBED_BASE_URL 未配置")
    last_error = "unknown"
    for url in _candidate_ollama_tag_urls(base_url):
        try:
            payload = _http_json("GET", url, timeout=timeout)
            models = payload.get("models") or []
            names: list[str] = []
            for item in models:
                if isinstance(item, dict):
                    names.append(str(item.get("name") or item.get("model") or "").strip())
            names = [item for item in names if item]
            has_model = model in names if names else False
            suffix = ", model found" if has_model else ", model not listed"
            return f"tags ok via {url}, models={len(names)}{suffix}"
        except Exception as exc:
            last_error = f"{url}: {exc}"
    raise RuntimeError(last_error)


def _check_embedding(sample_text: str) -> str:
    embeddings, provider, model = build_embeddings_from_env()
    vector = get_embedding(sample_text)
    if not vector:
        raise RuntimeError("embedding returned empty vector")
    return f"provider={provider}, model={model}, dim={len(vector)}"


def _check_qdrant(timeout: int, expected_dim: int | None = None) -> str:
    qdrant_url = _clean(os.getenv("QDRANT_URL"))
    if not qdrant_url:
        raise RuntimeError("QDRANT_URL 未配置")
    headers = _qdrant_headers()
    collections_payload = _http_json(
        "GET",
        f"{qdrant_url.rstrip('/')}/collections",
        headers=headers,
        timeout=timeout,
    )
    collections = collections_payload.get("result", {}).get("collections") or []
    collection_names = []
    for item in collections:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            if name:
                collection_names.append(name)

    inspected: list[str] = []
    configured_names = [
        _clean(os.getenv("QDRANT_COLLECTION")) or "domain",
        _clean(os.getenv("QDRANT_DOMAIN_COLLECTION")) or "domain_knowledge",
        _clean(os.getenv("QDRANT_MEMORY_COLLECTION")) or "memory",
    ]
    unique_names: list[str] = []
    for name in configured_names:
        if name and name not in unique_names:
            unique_names.append(name)

    for name in unique_names:
        try:
            info = _http_json(
                "GET",
                f"{qdrant_url.rstrip('/')}/collections/{name}",
                headers=headers,
                timeout=timeout,
            )
            size, distance, vector_name = _extract_qdrant_vector_info(info)
            piece = f"{name}:size={size},distance={distance or '?'}"
            if vector_name:
                piece += f",vector_name={vector_name}"
            if expected_dim and size and expected_dim != size:
                piece += f",dim_mismatch(expected={expected_dim})"
            inspected.append(piece)
        except Exception as exc:
            inspected.append(f"{name}:unavailable({exc})")

    return f"collections={len(collection_names)}, inspected=[{'; '.join(inspected)}]"


def _print_config_summary() -> None:
    print("Config summary")
    print(f"- env_file: {REPO_ROOT / '.env'}")
    print(f"- LANGFUSE_ENABLED: {_clean(os.getenv('LANGFUSE_ENABLED')) or '(default)'}")
    print(f"- LANGFUSE_BASE_URL: {_langfuse_host() or '(empty)'}")
    print(f"- LANGFUSE_PUBLIC_KEY: {_mask_secret(os.getenv('LANGFUSE_PUBLIC_KEY'))}")
    print(f"- LANGFUSE_SECRET_KEY: {_mask_secret(os.getenv('LANGFUSE_SECRET_KEY'))}")
    print(f"- QDRANT_URL: {_clean(os.getenv('QDRANT_URL')) or '(empty)'}")
    print(f"- QDRANT_COLLECTION: {_clean(os.getenv('QDRANT_COLLECTION')) or 'domain'}")
    print(f"- QDRANT_DOMAIN_COLLECTION: {_clean(os.getenv('QDRANT_DOMAIN_COLLECTION')) or 'domain_knowledge'}")
    print(f"- QDRANT_MEMORY_COLLECTION: {_clean(os.getenv('QDRANT_MEMORY_COLLECTION')) or 'memory'}")
    print(f"- QDRANT_API_KEY: {_mask_secret(os.getenv('QDRANT_API_KEY'))}")
    print(f"- OLLAMA_EMBED_BASE_URL: {_ollama_base_url() or '(empty)'}")
    print(f"- OLLAMA_EMBED_MODEL: {_clean(os.getenv('OLLAMA_EMBED_MODEL')) or 'nomic-embed-text:latest'}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Check runtime integrations from current .env")
    parser.add_argument(
        "--text",
        default="connectivity probe for embedding",
        help="sample text used for embedding test",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="HTTP timeout in seconds for service checks",
    )
    args = parser.parse_args()

    _print_config_summary()

    embedding_dim: int | None = None
    results: list[CheckResult] = []

    results.append(_time_check("langfuse", lambda: _check_langfuse(args.timeout)))
    results.append(_time_check("ollama", lambda: _check_ollama(args.timeout)))

    embedding_result = _time_check("embedding", lambda: _check_embedding(args.text))
    results.append(embedding_result)
    if embedding_result.ok:
        try:
            vector = get_embedding(args.text)
            embedding_dim = len(vector)
        except Exception:
            embedding_dim = None

    results.append(_time_check("qdrant", lambda: _check_qdrant(args.timeout, embedding_dim)))

    print("Results")
    failed = False
    for result in results:
        status = "PASS" if result.ok else "FAIL"
        print(f"- {result.name}: {status} ({result.elapsed_ms}ms) - {result.detail}")
        if not result.ok:
            failed = True

    print()
    print("Summary")
    print(f"- overall: {'FAIL' if failed else 'PASS'}")
    print(f"- checks: {len(results)}")
    print(f"- failed: {sum(1 for item in results if not item.ok)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
