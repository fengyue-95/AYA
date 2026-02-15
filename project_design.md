**状态流程：**

    graph TD:
    User((用户指令)) --> InputProcess[输入处理与意图识别]
    InputProcess --> MemoryRead[读取长期记忆/上下文]
    MemoryRead --> Planner{大脑/规划器 (LLM)}

    Planner -- 需要更多信息 --> AskUser[反问用户]
    Planner -- 任务已完成 --> Response[生成最终回复]
    Planner -- 生成子任务 --> ToolSelect[工具选择/代码生成]
    
    subgraph "执行沙箱 (Sandbox Environment)"
        ToolSelect --> CodeExec[代码解释器 (Python/Bash)]
        ToolSelect --> Browser[浏览器操作 (Playwright)]
        ToolSelect --> API[外部 API 调用]
        
        CodeExec --> ResultCheck
        Browser --> ResultCheck
        API --> ResultCheck
    end
    
    ResultCheck{执行结果检查}
    ResultCheck -- 报错/失败 --> ErrorHandle[错误修正与反思 (Self-Correction)]
    ErrorHandle --> Planner
    ResultCheck -- 成功 --> Observation[观测结果存入短期记忆]
    Observation --> Planner
    
    style Planner fill:#f96,stroke:#333,stroke-width:2px
    style User fill:#fff,stroke:#333,stroke-width:4px
    style "执行沙箱 (Sandbox Environment)" fill:#e1f5fe,stroke:#0277bd,stroke-width:2px,stroke-dasharray: 5 5



**short_memory:**

`{
  "user_intent": "分析 Apple 财报并画图",
  "plan_snapshot": [ // 动态更新的计划表
    {"id": 1, "task": "搜索财报", "status": "done", "result_summary": "已下载 PDF"},
    {"id": 2, "task": "读取数据", "status": "active"},
    {"id": 3, "task": "绘图", "status": "pending"}
  ],
  "tool_outputs": [ // 最近 N 轮的工具执行结果（防止上下文溢出）
    {"step": 1, "tool": "google_search", "output": "Found url...", "status": "success"}
  ],
  "scratchpad": "目前我拿到了 PDF，但是 PyMuPDF 读取失败，我准备尝试 PDFPlumber...", // 思维链草稿
  "retry_count": 1 // 当前步骤重试次数
}`
    

**long_memory**

    设计重点： 分为 事实记忆 (Semantic) 和 情景记忆 (Episodic)。
        知识库 (RAG): 存储文档、API 文档。
        经验库 (Episodic Memory - 关键): 存储**“过去成功的 Plan”**。
            机制: 当 Agent 成功完成“爬取动态网页”任务后，将这个任务的 Step 序列（Plan）向量化存储。
            作用: 下次用户问类似问题时，检索出这个 Plan 作为 Few-Shot Example 给 LLM，大幅提高成功率。