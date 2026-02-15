from __future__ import annotations

# 测试用例：browser_use 结构化 JSON 输出
import asyncio

from pydantic import BaseModel, Field

from service.browser_use_service import run_browser_task


class LinkItem(BaseModel):
    """链接项结构。"""

    text: str = Field(description="链接文本")
    href: str = Field(description="链接地址")


class PageExtraction(BaseModel):
    """页面抽取结果结构。"""

    h2: list[str] = Field(description="页面所有 h2 标题文本")
    links: list[LinkItem] = Field(description="页面所有链接及其地址")


async def main() -> None:
    task = (
        "查看杭州2026年2月20号，西溪湿地附近的酒店以及杭州的景点"
    )

    result = await run_browser_task(
        task,
        schema=PageExtraction,
    )

    # 如果传入了 schema，返回的是 Pydantic 对象
    print("result:", result.model_dump())


if __name__ == "__main__":
    asyncio.run(main())
