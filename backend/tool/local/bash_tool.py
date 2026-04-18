"""Local tool for executing bash commands."""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from backend.service.common.tool_loader import ToolSpec


DEFAULT_TIMEOUT = 30


def _normalize_working_dir(working_dir: Optional[str]) -> tuple[str | None, str | None]:
    if working_dir is None:
        return None, None
    raw = str(working_dir).strip()
    if not raw:
        return None, None
    cwd = Path(raw).expanduser().resolve()
    if not cwd.exists() or not cwd.is_dir():
        return None, f"工作目录不存在: {working_dir}"
    return str(cwd), None


def _build_command_env(extra_env: Optional[dict[str, Any]]) -> dict[str, str]:
    env = os.environ.copy()
    if not extra_env:
        return env
    for key, value in extra_env.items():
        if key is None:
            continue
        env[str(key)] = "" if value is None else str(value)
    return env


def _parse_timeout(value: Any, default: int = DEFAULT_TIMEOUT) -> tuple[int | None, str | None]:
    if value is None:
        return int(default), None
    if isinstance(value, str) and not value.strip():
        return int(default), None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, f"timeout 非法: {value}"
    if parsed <= 0:
        return None, "timeout 必须大于 0"
    return parsed, None


def _parse_pid(value: Any) -> tuple[int | None, str | None]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, "无效的 PID"
    if parsed <= 0:
        return None, "无效的 PID"
    return parsed, None


def _run_sync_command(
    command: str,
    *,
    timeout: int,
    cwd: str | None,
    env: dict[str, str],
    use_shell: bool,
) -> subprocess.CompletedProcess[str]:
    if use_shell:
        # 统一经 bash -lc 执行，确保 `cd` / `&&` / 重定向等 shell 语法可靠可用。
        return subprocess.run(
            ["bash", "-lc", command],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            env=env,
        )
    argv = shlex.split(command)
    if not argv:
        raise ValueError("command 不能为空")
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd,
        env=env,
    )


def bash_exec(
    command: str,
    timeout: int = DEFAULT_TIMEOUT,
    working_dir: Optional[str] = None,
    env: Optional[dict] = None,
    shell: bool = True,
) -> dict:
    """Execute a bash command in the terminal."""
    raw_command = str(command or "").strip()
    if not raw_command:
        return {"error": "command 不能为空"}
    timeout_value, timeout_error = _parse_timeout(timeout)
    if timeout_error:
        return {"error": timeout_error}

    cwd, cwd_error = _normalize_working_dir(working_dir)
    if cwd_error:
        return {"error": cwd_error}
    cmd_env = _build_command_env(env)
    use_shell = bool(shell)

    try:
        result = _run_sync_command(
            raw_command,
            timeout=int(timeout_value),
            cwd=cwd,
            env=cmd_env,
            use_shell=use_shell,
        )
        stdout = result.stdout or ""
        stderr = result.stderr or ""
        output = "\n".join(part for part in (stdout, f"[stderr] {stderr}" if stderr else "") if part)
        return {
            "status": "ok" if result.returncode == 0 else "error",
            "command": raw_command,
            "cwd": cwd or "",
            "shell": use_shell,
            "exit_code": int(result.returncode),
            "output": output,
            "stdout": stdout,
            "stderr": stderr,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        output = "\n".join(part for part in (stdout, f"[stderr] {stderr}" if stderr else "") if part)
        return {
            "status": "timeout",
            "error": f"命令执行超时: {timeout_value}秒",
            "command": raw_command,
            "cwd": cwd or "",
            "shell": use_shell,
            "output": output,
            "stdout": stdout,
            "stderr": stderr,
        }
    except FileNotFoundError as exc:
        missing = str(getattr(exc, "filename", "") or "").strip() or raw_command.split()[0]
        return {"error": f"命令不存在: {missing}"}
    except PermissionError:
        return {"error": f"权限不足: {raw_command}"}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"执行失败: {exc}"}


def bash_background(
    command: str,
    working_dir: Optional[str] = None,
    env: Optional[dict] = None,
    output_file: Optional[str] = None,
) -> dict:
    """Execute a bash command in the background."""
    raw_command = str(command or "").strip()
    if not raw_command:
        return {"error": "command 不能为空"}
    cwd, cwd_error = _normalize_working_dir(working_dir)
    if cwd_error:
        return {"error": cwd_error}
    cmd_env = _build_command_env(env)
    log_path = (
        str(Path(output_file).expanduser().resolve())
        if output_file and str(output_file).strip()
        else f"/tmp/bash_background_{int(time.time() * 1000)}.log"
    )

    log_fp = None
    try:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        log_fp = open(log_path, "a", encoding="utf-8")
        proc = subprocess.Popen(
            ["bash", "-lc", raw_command],
            cwd=cwd,
            env=cmd_env,
            stdout=log_fp,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        return {
            "status": "started",
            "pid": int(proc.pid),
            "command": raw_command,
            "cwd": cwd or "",
            "output_file": log_path,
            "message": f"后台进程已启动，PID: {proc.pid}",
        }
    except Exception as exc:
        return {"error": f"启动失败: {exc}"}
    finally:
        if log_fp is not None:
            try:
                log_fp.close()
            except Exception:
                pass


def _signal_process(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
        return
    except ProcessLookupError:
        raise
    except PermissionError:
        raise
    except Exception:
        # 兼容非进程组目标，回退到单进程信号。
        os.kill(pid, sig)


def bash_interrupt(pid: int) -> dict:
    """Send interrupt signal (Ctrl+C) to a running process."""
    pid_value, pid_error = _parse_pid(pid)
    if pid_error:
        return {"error": pid_error}

    try:
        _signal_process(int(pid_value), signal.SIGINT)
        return {
            "status": "ok",
            "pid": int(pid_value),
            "message": f"已发送 SIGINT 信号到进程/进程组 {pid}",
        }
    except ProcessLookupError:
        return {"error": f"进程不存在: {pid}"}
    except PermissionError:
        return {"error": f"权限不足，无法终止进程 {pid}"}
    except Exception as exc:
        return {"error": f"操作失败: {exc}"}


def bash_kill(pid: int) -> dict:
    """Forcefully terminate a running process."""
    pid_value, pid_error = _parse_pid(pid)
    if pid_error:
        return {"error": pid_error}

    try:
        _signal_process(int(pid_value), signal.SIGKILL)
        return {
            "status": "ok",
            "pid": int(pid_value),
            "message": f"已强制终止进程/进程组 {pid}",
        }
    except ProcessLookupError:
        return {"error": f"进程不存在: {pid}"}
    except PermissionError:
        return {"error": f"权限不足，无法终止进程 {pid}"}
    except Exception as exc:
        return {"error": f"操作失败: {exc}"}


TOOL_SPECS = [
    ToolSpec(
        name="bash_exec",
        description="Execute a bash command in the terminal，不能是中文，只能是可执行的命令",
        input_schema={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The bash command to execute"},
                "timeout": {"type": "integer", "description": "Command timeout in seconds, default 30"},
                "working_dir": {"type": "string", "description": "Working directory for command execution"},
                "env": {"type": "object", "description": "Additional environment variables"},
                "shell": {"type": "boolean", "description": "Whether to use shell execution, default True"},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
        handler=bash_exec,
    ),
    ToolSpec(
        name="bash_background",
        description="Execute a bash command in the background，不能是中文，只能是可执行的命令",
        input_schema={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The bash command to execute in background"},
                "working_dir": {"type": "string", "description": "Working directory for command execution"},
                "env": {"type": "object", "description": "Additional environment variables"},
                "output_file": {"type": "string", "description": "Output file path"},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
        handler=bash_background,
    ),
    ToolSpec(
        name="bash_interrupt",
        description="Send interrupt signal (Ctrl+C) to a running process，不能是中文，只能是可执行的命令",
        input_schema={
            "type": "object",
            "properties": {
                "pid": {"type": "integer", "description": "Process ID to interrupt"},
            },
            "required": ["pid"],
            "additionalProperties": False,
        },
        handler=bash_interrupt,
    ),
    ToolSpec(
        name="bash_kill",
        description="Forcefully terminate a running process，不能是中文，只能是可执行的命令",
        input_schema={
            "type": "object",
            "properties": {
                "pid": {"type": "integer", "description": "Process ID to kill"},
            },
            "required": ["pid"],
            "additionalProperties": False,
        },
        handler=bash_kill,
    ),
]
