"""Local tools for searching and downloading images."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from backend.service.common.session_file_store import (
    build_session_file_download_url,
    resolve_session_scoped_path,
)
from backend.service.common.tool_loader import ToolSpec
from backend.service.common.tool_runtime_events import (
    emit_generated_file,
    get_bound_run_id,
    get_bound_scope_run_id,
    get_bound_session_id,
)


_PROVIDER_ENV = {
    "pexels": "PEXELS_API_KEY",
    "unsplash": "UNSPLASH_ACCESS_KEY",
    "pixabay": "PIXABAY_API_KEY",
}

_DEFAULT_HTTP_TIMEOUT = 20


def _resolve_path_with_meta(raw_path: str) -> tuple[Path, dict[str, Any]]:
    text = str(raw_path or "").strip()
    session_id = get_bound_session_id()
    run_id = get_bound_scope_run_id() or get_bound_run_id()
    active_run_id = get_bound_run_id()
    if session_id:
        target, session_dir, relative_path = resolve_session_scoped_path(
            session_id,
            text,
            run_id=run_id or None,
        )
        session_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "session_scoped": True,
            "session_id": session_id,
            "run_id": run_id,
            "active_run_id": active_run_id,
            "session_dir": str(session_dir),
            "relative_path": relative_path,
            "download_url": build_session_file_download_url(session_id, relative_path, run_id=run_id or None),
        }
        return target, meta
    return Path(text).expanduser().resolve(), {}


def _parse_positive_int(value: Any, *, default: int, min_value: int = 1, max_value: int = 200) -> tuple[int | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        parsed = default
    else:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None, f"参数必须是整数: {value}"
    if parsed < min_value or parsed > max_value:
        return None, f"参数范围非法: {parsed}（允许范围 {min_value}-{max_value}）"
    return parsed, None


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", ""}:
        return False
    return bool(default)


def _require_api_key(provider: str) -> tuple[str | None, str | None]:
    env_name = _PROVIDER_ENV.get(provider)
    if not env_name:
        return None, f"不支持的 provider: {provider}（支持 pexels/unsplash/pixabay）"
    api_key = str(os.getenv(env_name, "") or "").strip()
    if not api_key:
        return None, f"缺少 API Key，请配置环境变量: {env_name}"
    return api_key, None


def _http_get_json(url: str, *, headers: dict[str, str], timeout: int) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
        data = json.loads(body)
        if isinstance(data, dict):
            return data
        raise RuntimeError("响应 JSON 非对象结构")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")
        except Exception:  # noqa: BLE001
            detail = str(exc.reason or "")
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"请求失败: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"响应 JSON 解析失败: {exc}") from exc


def _http_get_bytes(url: str, *, headers: dict[str, str], timeout: int) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = resp.read()
            content_type = str(resp.headers.get("Content-Type") or "").strip().lower()
        return content, content_type
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")
        except Exception:  # noqa: BLE001
            detail = str(exc.reason or "")
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"请求失败: {exc.reason}") from exc


def _normalize_provider(provider: str) -> str:
    return str(provider or "pexels").strip().lower() or "pexels"


def _normalize_orientation(provider: str, orientation: str) -> str:
    raw = str(orientation or "").strip().lower()
    if not raw:
        return ""
    if provider == "pexels":
        if raw in {"landscape", "portrait", "square"}:
            return raw
        return ""
    if provider == "unsplash":
        if raw == "square":
            return "squarish"
        if raw in {"landscape", "portrait", "squarish"}:
            return raw
        return ""
    if provider == "pixabay":
        if raw == "landscape":
            return "horizontal"
        if raw == "portrait":
            return "vertical"
        if raw in {"horizontal", "vertical"}:
            return raw
    return ""


def _search_pexels(*, query: str, api_key: str, per_page: int, page: int, orientation: str, timeout: int) -> dict[str, Any]:
    params: dict[str, Any] = {"query": query, "per_page": per_page, "page": page}
    normalized_orientation = _normalize_orientation("pexels", orientation)
    if normalized_orientation:
        params["orientation"] = normalized_orientation
    url = f"https://api.pexels.com/v1/search?{urllib.parse.urlencode(params)}"
    data = _http_get_json(
        url,
        headers={
            "Authorization": api_key,
            "User-Agent": "AYA/1.0",
        },
        timeout=timeout,
    )
    photos = data.get("photos")
    rows = photos if isinstance(photos, list) else []
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        src = row.get("src") if isinstance(row.get("src"), dict) else {}
        image_url = (
            str(src.get("large2x") or "")
            or str(src.get("large") or "")
            or str(src.get("original") or "")
            or str(src.get("medium") or "")
        )
        if not image_url:
            continue
        thumbnail_url = str(src.get("medium") or src.get("small") or src.get("tiny") or image_url)
        items.append(
            {
                "provider": "pexels",
                "id": str(row.get("id") or ""),
                "title": str(row.get("alt") or ""),
                "image_url": image_url,
                "thumbnail_url": thumbnail_url,
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "author_name": str(row.get("photographer") or ""),
                "author_url": str(row.get("photographer_url") or ""),
                "source_url": str(row.get("url") or ""),
            }
        )
    return {
        "provider": "pexels",
        "total": int(data.get("total_results") or len(items)),
        "items": items,
    }


def _search_unsplash(*, query: str, api_key: str, per_page: int, page: int, orientation: str, timeout: int) -> dict[str, Any]:
    params: dict[str, Any] = {"query": query, "per_page": per_page, "page": page}
    normalized_orientation = _normalize_orientation("unsplash", orientation)
    if normalized_orientation:
        params["orientation"] = normalized_orientation
    url = f"https://api.unsplash.com/search/photos?{urllib.parse.urlencode(params)}"
    data = _http_get_json(
        url,
        headers={
            "Authorization": f"Client-ID {api_key}",
            "Accept-Version": "v1",
            "User-Agent": "AYA/1.0",
        },
        timeout=timeout,
    )
    rows = data.get("results") if isinstance(data.get("results"), list) else []
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        urls = row.get("urls") if isinstance(row.get("urls"), dict) else {}
        user = row.get("user") if isinstance(row.get("user"), dict) else {}
        user_links = user.get("links") if isinstance(user.get("links"), dict) else {}
        links = row.get("links") if isinstance(row.get("links"), dict) else {}
        image_url = str(urls.get("regular") or urls.get("full") or urls.get("raw") or "")
        if not image_url:
            continue
        items.append(
            {
                "provider": "unsplash",
                "id": str(row.get("id") or ""),
                "title": str(row.get("alt_description") or row.get("description") or ""),
                "image_url": image_url,
                "thumbnail_url": str(urls.get("thumb") or urls.get("small") or image_url),
                "width": int(row.get("width") or 0),
                "height": int(row.get("height") or 0),
                "author_name": str(user.get("name") or ""),
                "author_url": str(user_links.get("html") or ""),
                "source_url": str(links.get("html") or ""),
            }
        )
    return {
        "provider": "unsplash",
        "total": int(data.get("total") or len(items)),
        "items": items,
    }


def _search_pixabay(*, query: str, api_key: str, per_page: int, page: int, orientation: str, timeout: int) -> dict[str, Any]:
    params: dict[str, Any] = {
        "key": api_key,
        "q": query,
        "per_page": per_page,
        "page": page,
        "image_type": "photo",
    }
    normalized_orientation = _normalize_orientation("pixabay", orientation)
    if normalized_orientation:
        params["orientation"] = normalized_orientation
    url = f"https://pixabay.com/api/?{urllib.parse.urlencode(params)}"
    data = _http_get_json(
        url,
        headers={
            "User-Agent": "AYA/1.0",
        },
        timeout=timeout,
    )
    rows = data.get("hits") if isinstance(data.get("hits"), list) else []
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        image_url = str(row.get("largeImageURL") or row.get("webformatURL") or row.get("previewURL") or "")
        if not image_url:
            continue
        user_name = str(row.get("user") or "")
        user_id = str(row.get("user_id") or "")
        author_url = f"https://pixabay.com/users/{user_name}-{user_id}/" if user_name and user_id else ""
        items.append(
            {
                "provider": "pixabay",
                "id": str(row.get("id") or ""),
                "title": str(row.get("tags") or ""),
                "image_url": image_url,
                "thumbnail_url": str(row.get("previewURL") or row.get("webformatURL") or image_url),
                "width": int(row.get("imageWidth") or row.get("webformatWidth") or 0),
                "height": int(row.get("imageHeight") or row.get("webformatHeight") or 0),
                "author_name": user_name,
                "author_url": author_url,
                "source_url": str(row.get("pageURL") or ""),
            }
        )
    return {
        "provider": "pixabay",
        "total": int(data.get("totalHits") or len(items)),
        "items": items,
    }


def search_images(
    query: str,
    provider: str = "pexels",
    per_page: int = 8,
    page: int = 1,
    orientation: str = "",
    timeout: int = _DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    """Search image candidates from supported providers."""
    text_query = str(query or "").strip()
    if not text_query:
        return {"error": "query 不能为空"}

    normalized_provider = _normalize_provider(provider)
    api_key, api_key_error = _require_api_key(normalized_provider)
    if api_key_error:
        return {"error": api_key_error}

    per_page_value, per_page_error = _parse_positive_int(per_page, default=8, min_value=1, max_value=80)
    if per_page_error:
        return {"error": f"per_page 无效: {per_page_error}"}
    page_value, page_error = _parse_positive_int(page, default=1, min_value=1, max_value=1000)
    if page_error:
        return {"error": f"page 无效: {page_error}"}
    timeout_value, timeout_error = _parse_positive_int(timeout, default=_DEFAULT_HTTP_TIMEOUT, min_value=1, max_value=120)
    if timeout_error:
        return {"error": f"timeout 无效: {timeout_error}"}

    try:
        if normalized_provider == "pexels":
            payload = _search_pexels(
                query=text_query,
                api_key=str(api_key),
                per_page=int(per_page_value),
                page=int(page_value),
                orientation=orientation,
                timeout=int(timeout_value),
            )
        elif normalized_provider == "unsplash":
            payload = _search_unsplash(
                query=text_query,
                api_key=str(api_key),
                per_page=int(per_page_value),
                page=int(page_value),
                orientation=orientation,
                timeout=int(timeout_value),
            )
        elif normalized_provider == "pixabay":
            payload = _search_pixabay(
                query=text_query,
                api_key=str(api_key),
                per_page=int(per_page_value),
                page=int(page_value),
                orientation=orientation,
                timeout=int(timeout_value),
            )
        else:
            return {"error": f"不支持的 provider: {normalized_provider}（支持 pexels/unsplash/pixabay）"}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"搜索失败: {exc}"}

    items = payload.get("items") if isinstance(payload.get("items"), list) else []
    return {
        "status": "ok",
        "provider": normalized_provider,
        "query": text_query,
        "page": int(page_value),
        "per_page": int(per_page_value),
        "count": len(items),
        "total": int(payload.get("total") or len(items)),
        "items": items,
    }


def _infer_filename_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    path_name = Path(urllib.parse.unquote(parsed.path or "")).name
    name = path_name.strip()
    if not name:
        return "image"
    return name


def _resolve_download_target(output_path: str, url: str) -> tuple[Path, dict[str, Any]]:
    text = str(output_path or "").strip()
    if not text:
        raise ValueError("output_path 不能为空")
    target, path_meta = _resolve_path_with_meta(text)

    treat_as_dir = text.endswith("/") or text.endswith("\\") or target.is_dir()
    if treat_as_dir:
        filename = _infer_filename_from_url(url)
        combined = str(Path(text) / filename)
        target, path_meta = _resolve_path_with_meta(combined)
    return target, path_meta


def download_image(
    url: str,
    output_path: str,
    overwrite: bool = False,
    timeout: int = _DEFAULT_HTTP_TIMEOUT,
    headers: dict[str, Any] | None = None,
    allow_non_image: bool = False,
) -> dict[str, Any]:
    """Download an image from URL to local/session-scoped path."""
    text_url = str(url or "").strip()
    if not text_url:
        return {"error": "url 不能为空"}
    if not text_url.lower().startswith(("http://", "https://")):
        return {"error": "url 必须是 http(s) 地址"}

    timeout_value, timeout_error = _parse_positive_int(timeout, default=_DEFAULT_HTTP_TIMEOUT, min_value=1, max_value=120)
    if timeout_error:
        return {"error": f"timeout 无效: {timeout_error}"}

    try:
        target_path, path_meta = _resolve_download_target(output_path, text_url)
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"output_path 解析失败: {exc}"}

    if target_path.exists() and not _parse_bool(overwrite, False):
        return {"error": f"目标文件已存在（如需覆盖请设置 overwrite=true）: {target_path}"}
    if target_path.exists() and target_path.is_dir():
        return {"error": f"目标路径是目录，请提供文件路径: {target_path}"}

    req_headers: dict[str, str] = {
        "User-Agent": "AYA/1.0",
        "Accept": "image/*,*/*;q=0.8",
    }
    if isinstance(headers, dict):
        for key, value in headers.items():
            k = str(key or "").strip()
            if not k:
                continue
            req_headers[k] = str(value or "")

    try:
        content, content_type = _http_get_bytes(
            text_url,
            headers=req_headers,
            timeout=int(timeout_value),
        )
    except Exception as exc:  # noqa: BLE001
        return {"error": f"下载失败: {exc}"}

    normalized_content_type = content_type.split(";")[0].strip().lower() if content_type else ""
    if (not _parse_bool(allow_non_image, False)) and normalized_content_type and not normalized_content_type.startswith("image/"):
        return {"error": f"下载内容不是图片: {normalized_content_type}"}

    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(content)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"写入失败: {exc}"}

    result: dict[str, Any] = {
        "status": "ok",
        "url": text_url,
        "path": str(target_path),
        "size": target_path.stat().st_size if target_path.exists() else 0,
        "content_type": normalized_content_type,
    }
    if path_meta:
        result.update(path_meta)
        emit_generated_file(
            {
                "session_id": str(path_meta.get("session_id") or ""),
                "run_id": str(path_meta.get("run_id") or ""),
                "path": str(target_path),
                "relative_path": str(path_meta.get("relative_path") or ""),
                "name": target_path.name,
                "size": target_path.stat().st_size if target_path.exists() else 0,
                "download_url": str(path_meta.get("download_url") or ""),
            }
        )
    return result


TOOL_SPECS = [
    ToolSpec(
        name="search_images",
        description="Search images from Pexels/Unsplash/Pixabay and return normalized image metadata.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词，例如 autumn, spring flowers"},
                "provider": {
                    "type": "string",
                    "description": "图片来源，支持 pexels / unsplash / pixabay，默认 pexels",
                },
                "per_page": {"type": "integer", "description": "每页返回数量，默认 8"},
                "page": {"type": "integer", "description": "页码，默认 1"},
                "orientation": {
                    "type": "string",
                    "description": "方向过滤（provider 兼容值：landscape/portrait/square）",
                },
                "timeout": {"type": "integer", "description": "请求超时秒数，默认 20"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=search_images,
    ),
    ToolSpec(
        name="download_image",
        description="Download image by URL to local or session-scoped file path.",
        input_schema={
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "图片 URL（http/https）"},
                "output_path": {
                    "type": "string",
                    "description": "输出路径（支持会话相对路径）。可传目录（以 / 结尾）自动使用 URL 文件名。",
                },
                "overwrite": {"type": "boolean", "description": "是否覆盖同名文件，默认 false"},
                "timeout": {"type": "integer", "description": "下载超时秒数，默认 20"},
                "headers": {"type": "object", "description": "可选请求头"},
                "allow_non_image": {"type": "boolean", "description": "允许下载非 image/* 内容，默认 false"},
            },
            "required": ["url", "output_path"],
            "additionalProperties": False,
        },
        handler=download_image,
    ),
]
