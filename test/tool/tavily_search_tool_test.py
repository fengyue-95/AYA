from __future__ import annotations

from tool.local import tavily_search_tool


def test_tavily_search_requires_api_key(monkeypatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    result = tavily_search_tool.tavily_search(query="AI 医疗")
    assert "error" in result
    assert "TAVILY_API_KEY" in str(result.get("error"))


def test_tavily_search_maps_response_payload(monkeypatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-test-key")
    monkeypatch.setattr(
        tavily_search_tool,
        "_http_post_json",
        lambda *_args, **_kwargs: {
            "query": "AI 医疗",
            "answer": "这是一个综合摘要。",
            "results": [
                {
                    "title": "Example Result A",
                    "url": "https://example.com/a",
                    "content": "A 内容摘要",
                    "score": 0.91,
                    "published_date": "2026-03-01",
                },
                {
                    "title": "Example Result B",
                    "url": "https://example.com/b",
                    "content": "B 内容摘要",
                    "score": 0.82,
                },
            ],
            "follow_up_questions": ["还有哪些落地案例？"],
        },
    )

    result = tavily_search_tool.tavily_search(
        query="AI 医疗",
        max_results=3,
        search_depth="advanced",
        include_answer=True,
    )

    assert result.get("status") == "ok"
    assert result.get("provider") == "tavily"
    assert result.get("query") == "AI 医疗"
    assert result.get("search_depth") == "advanced"
    assert result.get("count") == 2
    assert result.get("answer") == "这是一个综合摘要。"
    first = result.get("results", [])[0]
    assert first.get("title") == "Example Result A"
    assert first.get("url") == "https://example.com/a"
    assert first.get("content") == "A 内容摘要"


def test_tavily_search_rejects_invalid_max_results(monkeypatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-test-key")
    result = tavily_search_tool.tavily_search(query="AI 医疗", max_results=99)
    assert "error" in result
    assert "max_results" in str(result.get("error"))

