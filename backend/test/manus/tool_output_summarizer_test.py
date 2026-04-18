from __future__ import annotations

import json
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.tool_output_summarizer as summarizer_module
from backend.core.tool_output_summarizer import ToolOutputSummarizer, load_tool_summary_rules


def test_load_rules_from_env_pairs(monkeypatch) -> None:
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_METHODS", "query-tickets,maps_direction_driving")
    monkeypatch.setenv(
        "MANUS_TOOL_SUMMARY_PROMPTS",
        "请总结票务结果：{raw_output}||请总结驾车路径：{raw_output}",
    )
    rules = load_tool_summary_rules()
    assert rules["query-tickets"].startswith("请总结票务结果")
    assert rules["maps-direction-driving"].startswith("请总结驾车路径")


def test_summarize_if_needed_applies_for_configured_tool(monkeypatch) -> None:
    class FakeLLM:
        def invoke(self, _prompt: str):
            return SimpleNamespace(content="总结后结果")

    monkeypatch.setenv("MANUS_TOOL_SUMMARY_ENABLED", "1")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_METHODS", "query-tickets")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_PROMPTS", "请总结：{raw_output}")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_TRIGGER_CHARS", "10")
    monkeypatch.setattr(
        summarizer_module,
        "build_default_chat_llm",
        lambda *args, **kwargs: FakeLLM(),
    )

    summarizer = ToolOutputSummarizer(session_id="s-test")
    output, meta = summarizer.summarize_if_needed(
        tool_name="query_tickets",
        instruction="查询车票",
        raw_output="x" * 50,
    )
    assert output == "总结后结果"
    assert meta["tool_output_summary_applied"] is True
    assert meta["tool_output_summary_reason"] == "applied"


def test_summarize_if_needed_reads_rule_from_file(monkeypatch, tmp_path) -> None:
    class FakeLLM:
        def invoke(self, _prompt: str):
            return SimpleNamespace(content="文件规则总结")

    config_path = tmp_path / "summary_rules.json"
    config_path.write_text(
        json.dumps(
            {
                "query-tickets": "请按车次列表输出简要摘要：{raw_output}",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_ENABLED", "1")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_METHODS", "")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_PROMPTS", "")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_RULES_JSON", "")
    monkeypatch.setenv("MANUS_TOOL_SUMMARY_TRIGGER_CHARS", "10")
    monkeypatch.setattr(
        summarizer_module,
        "build_default_chat_llm",
        lambda *args, **kwargs: FakeLLM(),
    )

    summarizer = ToolOutputSummarizer(session_id="s-test")
    output, meta = summarizer.summarize_if_needed(
        tool_name="query-tickets",
        instruction="查询高铁",
        raw_output="{" + '"trains":[' + ("1," * 20) + "]}",
    )
    assert output == "文件规则总结"
    assert meta["tool_output_summary_applied"] is True
