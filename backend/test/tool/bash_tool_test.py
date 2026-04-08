from __future__ import annotations

import tempfile
import time
from pathlib import Path

from tool.local.bash_tool import bash_background, bash_exec, bash_interrupt


def test_bash_exec_supports_shell_builtins() -> None:
    result = bash_exec("cd /tmp && pwd")
    assert result.get("status") == "ok"
    assert int(result.get("exit_code", -1)) == 0
    assert str(result.get("stdout", "")).strip()


def test_bash_exec_without_shell_still_works_for_simple_command() -> None:
    result = bash_exec("echo hello", shell=False)
    assert result.get("status") == "ok"
    assert int(result.get("exit_code", -1)) == 0
    assert "hello" in str(result.get("stdout", ""))


def test_bash_exec_accepts_none_timeout_by_fallback_default() -> None:
    result = bash_exec("echo ok", timeout=None)
    assert result.get("status") == "ok"
    assert int(result.get("exit_code", -1)) == 0
    assert "ok" in str(result.get("stdout", ""))


def test_bash_background_interrupt_stops_following_commands() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        marker = Path(tmpdir) / "marker.txt"
        start = bash_background(f"sleep 3; touch {marker}")
        assert start.get("status") == "started"
        pid = int(start["pid"])

        time.sleep(0.2)
        interrupted = bash_interrupt(pid)
        assert interrupted.get("status") == "ok"

        time.sleep(3.2)
        assert not marker.exists()
