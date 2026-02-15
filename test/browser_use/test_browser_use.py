#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import os
from dotenv import load_dotenv
from browser_use import Agent
from browser_use.llm.models import ChatOpenAI  # 注意这里的导入

load_dotenv()

llm = ChatOpenAI(
    model="tstars2.0",
    api_key=os.getenv("IFLOW_API_KEY"),
    base_url=os.getenv("IFLOW_BASE_URL"),
)

async def main():
    agent = Agent(
        task="我想在京东买一台macbookpro笔记本电脑",
        llm=llm,
    )
    result = await agent.run()
    print("result:", result)

if __name__ == "__main__":
    asyncio.run(main())
