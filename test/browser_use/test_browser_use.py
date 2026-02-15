#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import os
from dotenv import load_dotenv
from browser_use import Agent
from browser_use.llm.models import ChatOpenAI  # 注意这里的导入

load_dotenv()

# llm = ChatOpenAI(
#     model="gpt-4o",
#     api_key=os.getenv("OPENAI_API_KEY"),
#     base_url=os.getenv("OPENAI_BASE_URL"),
# )

llm = ChatOpenAI(
    model="glm-4.6",
    api_key='sk-8cc567769f217888b87b44ef4881d021',
    base_url='https://apis.iflow.cn/v1'
)

async def main():
    agent = Agent(
        task="我想要去南京游玩，帮我查询南京热门景点",
        llm=llm,
        use_thinking=False
    )
    result = await agent.run()
    print("result:", result)

if __name__ == "__main__":
    asyncio.run(main())
