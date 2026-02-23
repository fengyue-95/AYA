import asyncio
import logging
import threading
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, model_validator
from tenacity import retry, stop_after_attempt, wait_exponential

from service.common.tool_loader import ToolSpec
from tool.local.base import BaseTool, ToolResult
from tool.local.search.base import SearchItem, WebSearchEngine

logger = logging.getLogger(__name__)

try:
    from config.config import config as _APP_CONFIG  # type: ignore
except Exception:  # noqa: BLE001
    _APP_CONFIG = None


def _get_search_config() -> Any:
    return getattr(_APP_CONFIG, "search_config", None)


def _run_coro_sync(coro: Any) -> Any:
    """在同步上下文安全执行协程。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result_box: dict[str, Any] = {}
    error_box: dict[str, BaseException] = {}

    def _target() -> None:
        try:
            result_box["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001
            error_box["error"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join()
    if "error" in error_box:
        raise error_box["error"]
    return result_box.get("value")


def _load_engine_class(engine_name: str) -> type[WebSearchEngine] | None:
    """按需加载引擎类，避免缺少单个依赖时阻塞整个工具模块。"""
    name = engine_name.strip().lower()
    try:
        if name == "google":
            from tool.local.search.google_search import GoogleSearchEngine

            return GoogleSearchEngine
        if name == "duckduckgo":
            from tool.local.search.duckduckgo_search import DuckDuckGoSearchEngine

            return DuckDuckGoSearchEngine
        if name == "bing":
            from tool.local.search.bing_search import BingSearchEngine

            return BingSearchEngine
        if name == "baidu":
            from tool.local.search.baidu_search import BaiduSearchEngine

            return BaiduSearchEngine
    except Exception as exc:  # noqa: BLE001
        logger.warning("load search engine failed: engine=%s err=%s", engine_name, exc)
        return None
    return None


def _build_engine_map() -> dict[str, WebSearchEngine]:
    engines: dict[str, WebSearchEngine] = {}
    for engine_name in ("google", "baidu", "duckduckgo", "bing"):
        cls = _load_engine_class(engine_name)
        if cls is None:
            continue
        try:
            engines[engine_name] = cls()
        except Exception as exc:  # noqa: BLE001
            logger.warning("init search engine failed: engine=%s err=%s", engine_name, exc)
    return engines


class SearchResult(BaseModel):
    """Represents a single search result returned by a search engine."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    position: int = Field(description="Position in search results")
    url: str = Field(description="URL of the search result")
    title: str = Field(default="", description="Title of the search result")
    description: str = Field(
        default="", description="Description or snippet of the search result"
    )
    source: str = Field(description="The search engine that provided this result")
    raw_content: Optional[str] = Field(
        default=None, description="Raw content from the search result page if available"
    )

    def __str__(self) -> str:
        """String representation of a search result."""
        return f"{self.title} ({self.url})"


class SearchMetadata(BaseModel):
    """Metadata about the search operation."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    total_results: int = Field(description="Total number of results found")
    language: str = Field(description="Language code used for the search")
    country: str = Field(description="Country code used for the search")


class SearchResponse(ToolResult):
    """Structured response from the web search tool, inheriting ToolResult."""

    query: str = Field(description="The search query that was executed")
    results: List[SearchResult] = Field(
        default_factory=list, description="List of search results"
    )
    metadata: Optional[SearchMetadata] = Field(
        default=None, description="Metadata about the search"
    )

    @model_validator(mode="after")
    def populate_output(self) -> "SearchResponse":
        """Populate output or error fields based on search results."""
        if self.error:
            return self

        result_text = [f"Search results for '{self.query}':"]

        for i, result in enumerate(self.results, 1):
            # Add title with position number
            title = result.title.strip() or "No title"
            result_text.append(f"\n{i}. {title}")

            # Add URL with proper indentation
            result_text.append(f"   URL: {result.url}")

            # Add description if available
            if result.description.strip():
                result_text.append(f"   Description: {result.description}")

            # Add content preview if available
            if result.raw_content:
                content_preview = result.raw_content[:1000].replace("\n", " ").strip()
                if len(result.raw_content) > 1000:
                    content_preview += "..."
                result_text.append(f"   Content: {content_preview}")

        # Add metadata at the bottom if available
        if self.metadata:
            result_text.extend(
                [
                    f"\nMetadata:",
                    f"- Total results: {self.metadata.total_results}",
                    f"- Language: {self.metadata.language}",
                    f"- Country: {self.metadata.country}",
                ]
            )

        self.output = "\n".join(result_text)
        return self


class WebContentFetcher:
    """Utility class for fetching web content."""

    @staticmethod
    async def fetch_content(url: str, timeout: int = 10) -> Optional[str]:
        """
        Fetch and extract the main content from a webpage.

        Args:
            url: The URL to fetch content from
            timeout: Request timeout in seconds

        Returns:
            Extracted text content or None if fetching fails
        """
        headers = {
            "WebSearch": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        }

        try:
            # Use asyncio to run requests in a thread pool
            response = await asyncio.get_event_loop().run_in_executor(
                None, lambda: requests.get(url, headers=headers, timeout=timeout)
            )

            if response.status_code != 200:
                logger.warning(
                    f"Failed to fetch content from {url}: HTTP {response.status_code}"
                )
                return None

            # Parse HTML with BeautifulSoup
            soup = BeautifulSoup(response.text, "html.parser")

            # Remove script and style elements
            for script in soup(["script", "style", "header", "footer", "nav"]):
                script.extract()

            # Get text content
            text = soup.get_text(separator="\n", strip=True)

            # Clean up whitespace and limit size (100KB max)
            text = " ".join(text.split())
            return text[:10000] if text else None

        except Exception as e:
            logger.warning(f"Error fetching content from {url}: {e}")
            return None


class WebSearch(BaseTool):
    """Search the web for information using various search engines."""

    name: str = "web_search"
    description: str = """Search the web for real-time information about any topic.
    This tool returns comprehensive search results with relevant information, URLs, titles, and descriptions.
    If the primary search engine fails, it automatically falls back to alternative engines."""
    parameters: dict = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "(required) The search query to submit to the search engine.",
            },
            "num_results": {
                "type": "integer",
                "description": "(optional) The number of search results to return. Default is 5.",
                "default": 5,
            },
            "lang": {
                "type": "string",
                "description": "(optional) Language code for search results (default: en).",
                "default": "en",
            },
            "country": {
                "type": "string",
                "description": "(optional) Country code for search results (default: us).",
                "default": "us",
            },
            "fetch_content": {
                "type": "boolean",
                "description": "(optional) Whether to fetch full content from result pages. Default is false.",
                "default": False,
            },
        },
        "required": ["query"],
    }
    _search_engine: dict[str, WebSearchEngine] = {}
    content_fetcher: WebContentFetcher = WebContentFetcher()

    async def execute(
        self,
        query: str,
        num_results: int = 5,
        lang: Optional[str] = None,
        country: Optional[str] = None,
        fetch_content: bool = False,
    ) -> SearchResponse:
        """
        Execute a Web search and return detailed search results.

        Args:
            query: The search query to submit to the search engine
            num_results: The number of search results to return (default: 5)
            lang: Language code for search results (default from config)
            country: Country code for search results (default from config)
            fetch_content: Whether to fetch content from result pages (default: False)

        Returns:
            A structured response containing search results and metadata
        """
        search_config = _get_search_config()
        # Get settings from config
        retry_delay = (
            getattr(search_config, "retry_delay", 60)
            if search_config
            else 60
        )
        max_retries = (
            getattr(search_config, "max_retries", 3)
            if search_config
            else 3
        )

        # Use config values for lang and country if not specified
        if lang is None:
            lang = (
                getattr(search_config, "lang", "en")
                if search_config
                else "en"
            )

        if country is None:
            country = (
                getattr(search_config, "country", "us")
                if search_config
                else "us"
            )

        search_params = {"lang": lang, "country": country}
        if not self._search_engine:
            self._search_engine = _build_engine_map()
        if not self._search_engine:
            return SearchResponse(
                query=query,
                error="No search engines are available in current environment.",
                results=[],
            )

        # Try searching with retries when all engines fail
        for retry_count in range(max_retries + 1):
            results = await self._try_all_engines(query, num_results, search_params)

            if results:
                # Fetch content if requested
                if fetch_content:
                    results = await self._fetch_content_for_results(results)

                # Return a successful structured response
                return SearchResponse(
                    status="success",
                    query=query,
                    results=results,
                    metadata=SearchMetadata(
                        total_results=len(results),
                        language=lang,
                        country=country,
                    ),
                )

            if retry_count < max_retries:
                # All engines failed, wait and retry
                logger.warning(
                    f"All search engines failed. Waiting {retry_delay} seconds before retry {retry_count + 1}/{max_retries}..."
                )
                await asyncio.sleep(retry_delay)
            else:
                logger.error(
                    f"All search engines failed after {max_retries} retries. Giving up."
                )

        # Return an error response
        return SearchResponse(
            query=query,
            error="All search engines failed to return results after multiple retries.",
            results=[],
        )

    async def _try_all_engines(
        self, query: str, num_results: int, search_params: Dict[str, Any]
    ) -> List[SearchResult]:
        """Try all search engines in the configured order."""
        engine_order = self._get_engine_order()
        failed_engines = []

        for engine_name in engine_order:
            engine = self._search_engine.get(engine_name)
            if engine is None:
                failed_engines.append(engine_name)
                continue
            logger.info(f"🔎 Attempting search with {engine_name.capitalize()}...")
            search_items = await self._perform_search_with_engine(
                engine, query, num_results, search_params
            )

            if not search_items:
                continue

            if failed_engines:
                logger.info(
                    f"Search successful with {engine_name.capitalize()} after trying: {', '.join(failed_engines)}"
                )

            # Transform search items into structured results
            return [
                SearchResult(
                    position=i + 1,
                    url=item.url,
                    title=item.title
                    or f"Result {i+1}",  # Ensure we always have a title
                    description=item.description or "",
                    source=engine_name,
                )
                for i, item in enumerate(search_items)
            ]

        if failed_engines:
            logger.error(f"All search engines failed: {', '.join(failed_engines)}")
        return []

    async def _fetch_content_for_results(
        self, results: List[SearchResult]
    ) -> List[SearchResult]:
        """Fetch and add web content to search results."""
        if not results:
            return []

        # Create tasks for each result
        tasks = [self._fetch_single_result_content(result) for result in results]

        # Type annotation to help type checker
        fetched_results = await asyncio.gather(*tasks)

        # Explicit validation of return type
        return [
            (
                result
                if isinstance(result, SearchResult)
                else SearchResult(**result.dict())
            )
            for result in fetched_results
        ]

    async def _fetch_single_result_content(self, result: SearchResult) -> SearchResult:
        """Fetch content for a single search result."""
        if result.url:
            content = await self.content_fetcher.fetch_content(result.url)
            if content:
                result.raw_content = content
        return result

    def _get_engine_order(self) -> List[str]:
        """Determines the order in which to try search engines."""
        search_config = _get_search_config()
        preferred = (
            getattr(search_config, "engine", "google").lower()
            if search_config
            else "google"
        )
        fallbacks = (
            [engine.lower() for engine in search_config.fallback_engines]
            if search_config
            and hasattr(search_config, "fallback_engines")
            else []
        )

        # Start with preferred engine, then fallbacks, then remaining engines
        engine_order = [preferred] if preferred in self._search_engine else []
        engine_order.extend(
            [
                fb
                for fb in fallbacks
                if fb in self._search_engine and fb not in engine_order
            ]
        )
        engine_order.extend([e for e in self._search_engine if e not in engine_order])

        return engine_order

    @retry(
        stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    async def _perform_search_with_engine(
        self,
        engine: WebSearchEngine,
        query: str,
        num_results: int,
        search_params: Dict[str, Any],
    ) -> List[SearchItem]:
        """Execute search with the given engine and parameters."""
        return await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: list(
                engine.perform_search(
                    query,
                    num_results=num_results,
                    lang=search_params.get("lang"),
                    country=search_params.get("country"),
                )
            ),
        )


def _engine_result_payload(
    *,
    query: str,
    source: str,
    items: list[SearchItem],
) -> dict[str, Any]:
    results = [
        {
            "position": index + 1,
            "url": item.url,
            "title": item.title or f"Result {index + 1}",
            "description": item.description or "",
            "source": source,
        }
        for index, item in enumerate(items)
    ]
    return {
        "status": "success",
        "query": query,
        "results": results,
        "metadata": {
            "total_results": len(results),
            "source": source,
        },
    }


def _run_single_engine_search(
    *,
    engine_name: str,
    query: str,
    num_results: int,
    lang: str | None,
    country: str | None,
) -> dict[str, Any]:
    engine_cls = _load_engine_class(engine_name.lower())
    if engine_cls is None:
        return {"error": f"unsupported_engine:{engine_name}"}
    try:
        items = list(
            engine_cls().perform_search(
                query=query,
                num_results=max(1, int(num_results)),
                lang=lang,
                country=country,
            )
        )
        return _engine_result_payload(query=query, source=engine_name.lower(), items=items)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{engine_name}_search_failed: {exc}"}


def web_search_tool(
    query: str,
    num_results: int = 5,
    engine: str = "auto",
    lang: str | None = None,
    country: str | None = None,
    fetch_content: bool = False,
) -> dict[str, Any]:
    """统一网络搜索工具（支持自动回退和指定引擎）。"""
    q = (query or "").strip()
    if not q:
        return {"error": "query 不能为空。"}

    engine_name = (engine or "auto").strip().lower()
    if engine_name != "auto":
        return _run_single_engine_search(
            engine_name=engine_name,
            query=q,
            num_results=num_results,
            lang=lang,
            country=country,
        )

    try:
        result = _run_coro_sync(
            WebSearch().execute(
                query=q,
                num_results=max(1, int(num_results)),
                lang=lang,
                country=country,
                fetch_content=bool(fetch_content),
            )
        )
        if hasattr(result, "model_dump"):
            return result.model_dump()
        if hasattr(result, "dict"):
            return result.dict()
        return {"status": "success", "query": q, "results": result}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"web_search_failed: {exc}"}


def google_search_tool(query: str, num_results: int = 5) -> dict[str, Any]:
    return _run_single_engine_search(
        engine_name="google",
        query=query,
        num_results=num_results,
        lang=None,
        country=None,
    )


def duckduckgo_search_tool(query: str, num_results: int = 5) -> dict[str, Any]:
    return _run_single_engine_search(
        engine_name="duckduckgo",
        query=query,
        num_results=num_results,
        lang=None,
        country=None,
    )


def bing_search_tool(query: str, num_results: int = 5) -> dict[str, Any]:
    return _run_single_engine_search(
        engine_name="bing",
        query=query,
        num_results=num_results,
        lang=None,
        country=None,
    )


def baidu_search_tool(query: str, num_results: int = 5) -> dict[str, Any]:
    return _run_single_engine_search(
        engine_name="baidu",
        query=query,
        num_results=num_results,
        lang=None,
        country=None,
    )


TOOL_SPECS = [
    ToolSpec(
        name="web_search",
        description="网络搜索（自动引擎回退或指定引擎）。",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词（必填）"},
                "num_results": {"type": "integer", "description": "返回结果数量", "default": 5},
                "engine": {
                    "type": "string",
                    "description": "搜索引擎：auto/google/duckduckgo/bing/baidu",
                    "default": "auto",
                },
                "lang": {"type": "string", "description": "语言代码（可选）"},
                "country": {"type": "string", "description": "国家代码（可选）"},
                "fetch_content": {"type": "boolean", "description": "是否抓取结果页正文", "default": False},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=web_search_tool,
    ),
    ToolSpec(
        name="google_search",
        description="Google 搜索。",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词（必填）"},
                "num_results": {"type": "integer", "description": "返回结果数量", "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=google_search_tool,
    ),
    ToolSpec(
        name="duckduckgo_search",
        description="DuckDuckGo 搜索。",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词（必填）"},
                "num_results": {"type": "integer", "description": "返回结果数量", "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=duckduckgo_search_tool,
    ),
    ToolSpec(
        name="bing_search",
        description="Bing 搜索。",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词（必填）"},
                "num_results": {"type": "integer", "description": "返回结果数量", "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=bing_search_tool,
    ),
    ToolSpec(
        name="baidu_search",
        description="百度搜索。",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词（必填）"},
                "num_results": {"type": "integer", "description": "返回结果数量", "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=baidu_search_tool,
    ),
]


if __name__ == "__main__":
    web_search = WebSearch()
    search_response = asyncio.run(
        web_search.execute(
            query="Python programming", fetch_content=True, num_results=1
        )
    )
    print(search_response.to_tool_result())
