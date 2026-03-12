## Context
当前项目的 LLM 能力已经形成两条路径：
- 现役路径：`service.common.langchain_factory` + 聊天主链路 + `QwenOmniAgent`
- legacy 路径：`llm/agent_factory.py`、`llm/openai_agent*.py`、`llm/deepseek_agent*.py`、`util/*json_guard.py`

legacy 路径仍有测试与文档依赖，但没有进入当前 `service/api/manus` 执行主链路。

## Goals / Non-Goals
- Goals:
  - 让目录结构清晰体现“现役”和“legacy”的边界。
  - 保证现役主链路的 import 面更稳定，避免误用 legacy 模块。
  - 保留 legacy 模块的可运行性，便于历史测试或实验代码继续使用。
- Non-Goals:
  - 不重写旧 Agent 实现逻辑。
  - 不将 legacy Agent 再接回现役主链路。
  - 不改变现役聊天、RAG、Manus 执行链路行为。

## Decisions
- Decision: 将 `AgentFactory`、OpenAI/DeepSeek 旧 Agent 封装及其 JSON guard/schema 辅助模块统一迁入 `llm/legacy/` 命名空间。
  - Rationale: 这些模块都属于旧 LLM 封装层，放到同一命名空间后，意图最清晰。
- Decision: `QwenOmniAgent` 继续保留在 `llm/` 顶层。
  - Rationale: 它当前仍被 `service/chat/llm_generation.py` 使用，属于现役代码。
- Decision: `llm/__init__.py` 不再把 legacy 工厂作为默认包导出。
  - Rationale: 顶层导出应只暴露现役模块，避免误导业务代码。
- Decision: 测试与文档更新为新路径；legacy 测试继续保留在原测试目录。
  - Rationale: 本次目标是边界收口，不是测试体系重构。

## Risks / Trade-offs
- 风险：部分隐式导入路径可能遗漏，导致旧测试或脚本失效。
  - Mitigation: 全局引用扫描 + 定点 py_compile + legacy 测试定点回归。
- 风险：把 legacy 代码迁入 `llm/legacy/` 后，外部脚本若直接 import 旧路径会失效。
  - Mitigation: 更新仓库内文档；如有必要，可保留短期兼容 re-export，但不继续在业务代码里使用。

## Migration Plan
1. 新建 `llm/legacy/` 目录承接旧 Agent 与 JSON guard/schema 模块。
2. 更新仓库内所有 import 到新路径。
3. 调整 `llm/__init__.py` 的导出边界。
4. 更新文档与测试。
5. 回归现役 `QwenOmniAgent` 路径与 legacy 测试样例。
