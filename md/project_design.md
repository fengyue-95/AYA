**状态流程：**

    graph TD:
    User((用户指令)) --> 用户输入归一化处理  -->  InputProcess[输入处理与意图识别]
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

```angular2html
{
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
}
```
    

**long_memory**

    设计重点： 分为 事实记忆 (Semantic) 和 情景记忆 (Episodic)。
        知识库 (RAG): 存储文档、API 文档。
        经验库 (Episodic Memory - 关键): 存储**“过去成功的 Plan”**。
            机制: 当 Agent 成功完成“爬取动态网页”任务后，将这个任务的 Step 序列（Plan）向量化存储。
            作用: 下次用户问类似问题时，检索出这个 Plan 作为 Few-Shot Example 给 LLM，大幅提高成功率。



**计划与执行 (Planning & Execution)**

    1. 分解计划 (The Planner)
        初次规划: 收到 User Prompt 后，先生成一个 DAG (有向无环图) 或 线性 List。
        动态调整: 计划不是静态的。每完成一步，都要更新计划状态。

    2. 执行步骤 (The Executor)
        这是具体的干活环节。
            Prompt 策略: 给 LLM 看当前的 plan_snapshot 和 scratchpad，问它：“基于当前计划，下一步该调用什么工具？”
            原子性: 每个 Step 最好只做一件事（例如：只写代码，不运行；或者只运行，不分析）。
    3、 结果评估 (Evaluation / Critic)
        这是决定“是否结束”或“是否返工”的关卡。

        评估维度：
        完整性检查: 用户要求了 3 点，结果里包含 3 点吗？（利用 LLM 充当 Verifier）。
        格式合规: 代码是否能运行？文件是否已生成？（这是硬性检查）。
        幻觉检测: 结果里的数据是否有来源支撑？

    流程设计
        graph TD
        Exec[执行动作] --> Result{产出结果}
        Result --> Critic[评估器 (LLM + Rule)]
        
        Critic -- 通过 --> Finish[结束任务/输出]
        Critic -- 结果为空 --> ImplicitError[隐性错误处理]
        Critic -- 格式错误/偏离目标 --> ExplicitError[显性错误处理]
        
        ExplicitError --> RePlan[修正计划/重试]
        ImplicitError --> RePlan

    4、 失败策略 (Failure Handling Strategy)
        1. 显性错误 (Explicit Errors)
            指程序抛出的异常、非 200 状态码、超时。
    
            策略 A: 自愈 (Self-Healing)
            动作: 将 stderr (错误日志) 完整喂回给 LLM。
            Prompt: "你刚才运行的代码报错了，错误信息是 X。请分析原因，并生成修复后的代码。"
            限制: 设置 max_retries = 3。超过 3 次，停止死磕，升级策略。
            
            策略 B: 降级 (Fallback)
            如果 Playwright 爬虫失败（被反爬），自动降级为 Google Search API 获取摘要，或者尝试访问 Web Archive。

        2. 隐性错误 (Implicit Errors) (最难搞的部分)
        指代码没报错，但 Agent 正在胡说八道、死循环或做无用功。
        
        场景 1: 死循环 (Loop Detection)
        现象: Agent 连续 3 次调用同一个工具，参数也差不多。
        策略: 维护一个 action_hash 历史。如果 hash(current_action) == hash(last_action) 连续出现，强制中断，Prompt 提示："你陷入了循环，请尝试完全不同的方法，或者向用户求助。"
        
        场景 2: 假成功 (Empty Success)
        现象: 代码运行成功，但输出是 "Data: []"。
        策略: 防御性编程检查。在 Tool 内部预埋断言。例如爬虫工具，如果返回 HTML 长度 < 500 字符，直接抛出显性错误 "Content suspicious low"，强迫 LLM 重新思考。
        
        场景 3: 任务跑偏 (Task Drift)
        现象: 并在做了 10 步之后，Agent 忘记了用户最初是要“画图”，而是在不停地“整理数据”。
        策略: 定期回顾 (Periodic Review)。每执行 N 步，强制调用一次 Reviewer LLM，对比 Initial User Goal 和 Current State。如果不匹配，触发 Re-Plan 修正。


# **总架构图**

    graph TD
        UserInput --> IntentAnalysis[意图识别 & 记忆检索]
        IntentAnalysis --> InitialPlan[生成初始计划]
    
        subgraph "主循环 (ReAct Loop)"
            InitialPlan --> CheckState{检查状态}
            CheckState -- 任务未完 --> SelectStep[选取当前子任务]
            SelectStep --> GenerateAction[LLM 生成工具调用]
            
            GenerateAction --> Execution[沙箱执行 (Code/Browser)]
            
            Execution -- 显性错误 (Exception) --> ErrorHandler[错误日志注入 LLM]
            Execution -- 执行成功 --> ResultEval[结果评估 (Critic)]
            
            ResultEval -- 隐性错误 (Loop/Empty) --> StrategySwitch[切换策略/降级]
            ResultEval -- 符合预期 --> UpdateMemory[更新短期记忆 & 计划状态]
            
            ErrorHandler --> GenerateAction
            StrategySwitch --> GenerateAction
            UpdateMemory --> CheckState
        end
        
        CheckState -- 全部完成 --> FinalResponse[生成最终报告]
        FinalResponse --> EpisodicMemory[存储成功路径到长期记忆]
        
        style Execution fill:#ffcccc,stroke:#333
        style ErrorHandler fill:#ffeb3b,stroke:#333
        style ResultEval fill:#c8e6c9,stroke:#333