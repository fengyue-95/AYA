"""MCP 服务注册中心（统一读取 tool/mcp/*.json）。

设计目标：
- 统一 MCP 配置来源，避免多处重复解析 JSON。
- 对 transport、必填字段做基础校验，保证运行期稳定性。
- 支持 `${ENV_VAR}` 形式的环境变量替换，避免明文密钥写入仓库。
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# 仅支持 ${VAR_NAME} 这种安全且可读性高的占位格式。
_ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_RISK_LEVELS = {"low", "medium", "high"}


@dataclass(frozen=True)
class MCPToolConfig:
    """MCP 工具声明。"""

    name: str
    description: str
    input_schema: dict[str, Any]
    path: str | None = None
    method: str = "POST"


@dataclass(frozen=True)
class MCPServerConfig:
    """MCP 服务声明。"""

    server_id: str
    name: str
    description: str
    transport: str
    base_url: str | None
    headers: dict[str, str]
    timeout: int
    command: str | None
    args: list[str]
    env: dict[str, str]
    cwd: str | None
    tools: list[MCPToolConfig]
    enabled: bool = True
    risk_level: str = "low"
    hitl_required: bool = False


def _default_mcp_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "tool" / "mcp"


def _as_text(value: Any) -> str:
    return str(value or "").strip()


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raw = _as_text(value).lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _resolve_env_placeholders(value: str) -> str:
    """替换字符串中的 ${ENV_VAR} 片段。"""
    if "${" not in value:
        return value

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        return os.getenv(var_name, "")

    return _ENV_VAR_PATTERN.sub(_replace, value)


def _resolve_mapping(raw: dict[str, Any] | None) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for key, value in (raw or {}).items():
        name = _as_text(key)
        if not name:
            continue
        text = _resolve_env_placeholders(_as_text(value))
        resolved[name] = text
    return resolved


def _parse_tool_configs(raw_tools: Any) -> list[MCPToolConfig]:
    tools: list[MCPToolConfig] = []
    for item in raw_tools or []:
        if not isinstance(item, dict):
            continue
        name = _as_text(item.get("name"))
        if not name:
            continue
        tools.append(
            MCPToolConfig(
                name=name,
                description=_as_text(item.get("description")),
                input_schema=dict(item.get("input_schema") or {}),
                path=_as_text(item.get("path")) or None,
                method=_as_text(item.get("method")).upper() or "POST",
            )
        )
    return tools


def _parse_timeout(raw: Any, default: int = 15) -> int:
    try:
        value = int(raw if raw is not None else default)
    except Exception:
        value = default
    return max(1, value)


def _parse_risk_level(raw: Any) -> str:
    value = _as_text(raw).lower() or "low"
    if value not in _RISK_LEVELS:
        return "low"
    return value


def _parse_server_config(file_stem: str, raw: dict[str, Any]) -> MCPServerConfig | None:
    server_id = _as_text(raw.get("server_id")) or file_stem
    name = _as_text(raw.get("name"))
    description = _as_text(raw.get("description"))
    transport = _as_text(raw.get("transport")).lower() or "http"
    if transport not in {"http", "sse", "stdio"}:
        logger.warning("mcp config skipped: server=%s invalid transport=%s", server_id, transport)
        return None

    base_url = _resolve_env_placeholders(_as_text(raw.get("base_url"))) or None
    command = _resolve_env_placeholders(_as_text(raw.get("command"))) or None
    args = [_resolve_env_placeholders(_as_text(arg)) for arg in (raw.get("args") or []) if _as_text(arg)]
    cwd = _resolve_env_placeholders(_as_text(raw.get("cwd"))) or None

    # 关键字段校验：不同 transport 的必填项不同。
    if transport in {"http", "sse"} and not base_url:
        logger.warning("mcp config skipped: server=%s missing base_url", server_id)
        return None
    if transport == "stdio" and not command:
        logger.warning("mcp config skipped: server=%s missing command", server_id)
        return None

    return MCPServerConfig(
        server_id=server_id,
        name=name,
        description=description,
        transport=transport,
        base_url=base_url,
        headers=_resolve_mapping(raw.get("headers")),
        timeout=_parse_timeout(raw.get("timeout")),
        command=command,
        args=args,
        env=_resolve_mapping(raw.get("env")),
        cwd=cwd,
        tools=_parse_tool_configs(raw.get("tools")),
        enabled=_as_bool(raw.get("enabled"), default=True),
        risk_level=_parse_risk_level(raw.get("risk_level")),
        hitl_required=_as_bool(raw.get("hitl_required"), default=False),
    )


@lru_cache(maxsize=16)
def load_mcp_registry(base_dir: str | None = None) -> dict[str, MCPServerConfig]:
    """加载 MCP 服务注册表（JSON -> 结构化对象）。"""
    registry: dict[str, MCPServerConfig] = {}
    mcp_dir = Path(base_dir).expanduser() if base_dir else _default_mcp_dir()
    if not mcp_dir.exists():
        return registry

    for item in sorted(mcp_dir.iterdir()):
        if item.suffix.lower() != ".json":
            continue
        try:
            raw = json.loads(item.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("mcp config parse failed: file=%s err=%s", item, exc)
            continue
        if not isinstance(raw, dict):
            logger.warning("mcp config skipped: file=%s root is not object", item)
            continue
        server = _parse_server_config(item.stem, raw)
        if server is None:
            continue
        if not server.enabled:
            logger.info("mcp config disabled: server=%s", server.server_id)
            continue
        registry[server.server_id] = server
    return registry


def reset_mcp_registry_cache() -> None:
    """清空 MCP 注册缓存（测试/热加载场景使用）。"""
    load_mcp_registry.cache_clear()
