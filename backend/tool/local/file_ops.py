"""Local tools for file operations."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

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


def _as_bool(value: object, default: bool = False) -> bool:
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


def _resolve_path_with_meta(raw_path: str) -> tuple[Path, dict]:
    text = str(raw_path or "").strip()
    session_id = get_bound_session_id()
    run_id = get_bound_scope_run_id() or get_bound_run_id()
    active_run_id = get_bound_run_id()
    if session_id:
        target, session_dir, relative_path = resolve_session_scoped_path(session_id, text, run_id=run_id or None)
        # 确保会话作用域根目录存在，避免后续 mkdir(parents=False) 报目录不存在。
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


def _resolve_path(raw_path: str) -> Path:
    path, _ = _resolve_path_with_meta(raw_path)
    return path


def _exists_type(path: Path) -> str:
    if path.is_dir():
        return "dir"
    if path.is_file():
        return "file"
    return "none"


def file_read(path: str, encoding: str = "utf-8", auto_create: bool = False) -> dict:
    """读取文件内容。"""
    if not path:
        return {"error": "path 不能为空"}

    try:
        file_path, path_meta = _resolve_path_with_meta(path)
        created = False
        if not file_path.exists():
            if not _as_bool(auto_create, False):
                return {"error": f"文件不存在: {path}"}
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.touch(exist_ok=True)
            created = True
        if not file_path.is_file():
            return {"error": f"不是文件: {path}"}

        content = file_path.read_text(encoding=encoding)
        result = {
            "status": "ok",
            "path": str(file_path),
            "size": file_path.stat().st_size,
            "content": content,
            "auto_created": created,
        }
        if path_meta:
            result.update(path_meta)
        return result
    except UnicodeDecodeError as exc:
        return {"error": f"文件编码错误: {exc}"}
    except Exception as exc:
        return {"error": f"读取失败: {exc}"}


def file_write(path: str, content: str, encoding: str = "utf-8", append: bool = False) -> dict:
    """写入文件内容。"""
    if not path:
        return {"error": "path 不能为空"}
    if content is None:
        return {"error": "content 不能为空"}

    try:
        file_path, path_meta = _resolve_path_with_meta(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        append_flag = _as_bool(append, False)
        mode = "a" if append_flag else "w"
        with open(file_path, mode, encoding=encoding) as f:
            f.write(str(content))

        result = {
            "status": "ok",
            "path": str(file_path),
            "size": file_path.stat().st_size,
            "mode": "append" if append_flag else "write",
        }
        if path_meta:
            result.update(path_meta)
            emit_generated_file(
                {
                    "session_id": str(path_meta.get("session_id") or ""),
                    "run_id": str(path_meta.get("run_id") or ""),
                    "path": str(file_path),
                    "relative_path": str(path_meta.get("relative_path") or ""),
                    "name": file_path.name,
                    "size": file_path.stat().st_size,
                    "download_url": str(path_meta.get("download_url") or ""),
                }
            )
        return result
    except Exception as exc:
        return {"error": f"写入失败: {exc}"}


def file_list(path: str = ".", pattern: Optional[str] = None, auto_create: bool = True) -> dict:
    """列出目录内容。"""
    raw_path = path or "."
    try:
        dir_path = _resolve_path(raw_path)
        created = False
        if not dir_path.exists():
            if not _as_bool(auto_create, True):
                return {"error": f"目录不存在: {raw_path}"}
            dir_path.mkdir(parents=True, exist_ok=True)
            created = True
        if not dir_path.is_dir():
            return {"error": f"不是目录: {raw_path}"}

        items = list(dir_path.glob(pattern)) if pattern else list(dir_path.iterdir())
        result = []
        for item in items:
            stat = item.stat()
            result.append(
                {
                    "name": item.name,
                    "type": "dir" if item.is_dir() else "file",
                    "size": stat.st_size,
                    "path": str(item),
                }
            )
        result.sort(key=lambda x: (x["type"], x["name"]))

        return {
            "status": "ok",
            "path": str(dir_path),
            "count": len(result),
            "items": result,
            "auto_created": created,
        }
    except Exception as exc:
        return {"error": f"列出失败: {exc}"}


def file_exists(path: str) -> dict:
    """检查文件或目录是否存在。"""
    if not path:
        return {"error": "path 不能为空"}

    try:
        file_path = _resolve_path(path)
        return {
            "status": "ok",
            "path": str(file_path),
            "exists": file_path.exists(),
            "type": _exists_type(file_path),
        }
    except Exception as exc:
        return {"error": f"检查失败: {exc}"}


def file_delete(path: str, recursive: bool = False) -> dict:
    """删除文件或目录。"""
    if not path:
        return {"error": "path 不能为空"}

    try:
        file_path = _resolve_path(path)
        if not file_path.exists():
            return {"error": f"不存在: {path}"}

        if file_path.is_dir():
            if not _as_bool(recursive, False):
                return {"error": f"是目录，请使用 recursive=true: {path}"}
            shutil.rmtree(file_path)
        else:
            file_path.unlink()

        return {
            "status": "ok",
            "path": str(file_path),
            "deleted": True,
        }
    except Exception as exc:
        return {"error": f"删除失败: {exc}"}


def file_mkdir(path: str, parents: bool = True) -> dict:
    """创建目录。"""
    if not path:
        return {"error": "path 不能为空"}

    try:
        dir_path = _resolve_path(path)
        parents_flag = _as_bool(parents, True)
        used_fallback = False
        try:
            dir_path.mkdir(parents=parents_flag, exist_ok=True)
        except FileNotFoundError:
            # 兜底：当上层传了 parents=false 且父目录不存在时，自动升级为递归创建。
            dir_path.mkdir(parents=True, exist_ok=True)
            used_fallback = True
        return {
            "status": "ok",
            "path": str(dir_path),
            "created": True,
            "parents": parents_flag,
            "fallback_recursive": used_fallback,
        }
    except Exception as exc:
        return {"error": f"创建失败: {exc}"}


def file_copy(src: str, dst: str, overwrite: bool = False) -> dict:
    """复制文件或目录。"""
    if not src or not dst:
        return {"error": "src 和 dst 不能为空"}

    try:
        src_path = _resolve_path(src)
        dst_path = _resolve_path(dst)
        if not src_path.exists():
            return {"error": f"源不存在: {src}"}

        if src_path.is_dir():
            target = dst_path
            if target.exists():
                if not _as_bool(overwrite, False):
                    return {"error": f"目标已存在: {dst}"}
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.copytree(src_path, target)
            final_dst = target
        else:
            target = dst_path
            if target.exists() and target.is_dir():
                target = target / src_path.name
            if target.exists():
                if not _as_bool(overwrite, False):
                    return {"error": f"目标已存在: {str(target)}"}
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, target)
            final_dst = target

        return {
            "status": "ok",
            "src": str(src_path),
            "dst": str(final_dst),
            "copied": True,
        }
    except Exception as exc:
        return {"error": f"复制失败: {exc}"}


def file_move(src: str, dst: str, overwrite: bool = False) -> dict:
    """移动文件或目录。"""
    if not src or not dst:
        return {"error": "src 和 dst 不能为空"}

    try:
        src_path = _resolve_path(src)
        dst_path = _resolve_path(dst)
        if not src_path.exists():
            return {"error": f"源不存在: {src}"}

        target = dst_path
        if dst_path.exists() and dst_path.is_dir():
            target = dst_path / src_path.name

        if target.exists():
            if not _as_bool(overwrite, False):
                return {"error": f"目标已存在: {str(target)}"}
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()

        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_path), str(target))

        return {
            "status": "ok",
            "src": str(src_path),
            "dst": str(target),
            "moved": True,
        }
    except Exception as exc:
        return {"error": f"移动失败: {exc}"}


def file_info(path: str) -> dict:
    """获取文件或目录详细信息。"""
    if not path:
        return {"error": "path 不能为空"}

    try:
        file_path = _resolve_path(path)
        if not file_path.exists():
            return {"error": f"不存在: {path}"}
        stat = file_path.stat()
        return {
            "status": "ok",
            "path": str(file_path),
            "name": file_path.name,
            "type": "dir" if file_path.is_dir() else "file",
            "size": stat.st_size,
            "created": stat.st_ctime,
            "modified": stat.st_mtime,
            "accessed": stat.st_atime,
        }
    except Exception as exc:
        return {"error": f"获取信息失败: {exc}"}


TOOL_SPECS = [
    ToolSpec(
        name="file_read",
        description="读取文件内容",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "encoding": {"type": "string", "description": "文件编码，默认 utf-8"},
                "auto_create": {"type": "boolean", "description": "文件不存在时自动创建空文件，默认 false"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=file_read,
    ),
    ToolSpec(
        name="file_write",
        description="写入文件内容",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "content": {"type": "string", "description": "写入内容"},
                "encoding": {"type": "string", "description": "文件编码，默认 utf-8"},
                "append": {"type": "boolean", "description": "是否追加模式，默认 false"},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
        handler=file_write,
    ),
    ToolSpec(
        name="file_list",
        description="列出目录内容",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目录路径，默认当前目录"},
                "pattern": {"type": "string", "description": "文件名匹配模式（可选）"},
                "auto_create": {"type": "boolean", "description": "目录不存在时自动创建，默认 true"},
            },
            "additionalProperties": False,
        },
        handler=file_list,
    ),
    ToolSpec(
        name="file_exists",
        description="检查文件或目录是否存在",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件或目录路径"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=file_exists,
    ),
    ToolSpec(
        name="file_delete",
        description="删除文件或目录",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件或目录路径"},
                "recursive": {"type": "boolean", "description": "是否递归删除目录，默认 false"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=file_delete,
    ),
    ToolSpec(
        name="file_mkdir",
        description="创建目录",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目录路径"},
                "parents": {"type": "boolean", "description": "是否创建父目录，默认 true"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=file_mkdir,
    ),
    ToolSpec(
        name="file_copy",
        description="复制文件或目录",
        input_schema={
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "源路径"},
                "dst": {"type": "string", "description": "目标路径"},
                "overwrite": {"type": "boolean", "description": "是否覆盖已存在文件，默认 false"},
            },
            "required": ["src", "dst"],
            "additionalProperties": False,
        },
        handler=file_copy,
    ),
    ToolSpec(
        name="file_move",
        description="移动文件或目录",
        input_schema={
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "源路径"},
                "dst": {"type": "string", "description": "目标路径"},
                "overwrite": {"type": "boolean", "description": "是否覆盖已存在文件，默认 false"},
            },
            "required": ["src", "dst"],
            "additionalProperties": False,
        },
        handler=file_move,
    ),
    ToolSpec(
        name="file_info",
        description="获取文件或目录详细信息",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件或目录路径"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=file_info,
    ),
]
