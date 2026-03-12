# Change: 收敛现役与 legacy 的 LLM 封装边界

## Why
当前代码库同时存在两套 LLM 封装路径：
1. 现役主链路使用 `service.common.langchain_factory`、`build_default_chat_llm`、`QwenOmniAgent`。
2. 旧封装层保留了 `llm/agent_factory.py`、`llm/openai_agent*.py`、`llm/deepseek_agent*.py` 以及 `util/*json_guard.py`。

这两套路径的职责边界已经模糊，且旧封装层基本不在 `service/api/manus` 主链路中使用，继续混放会增加维护成本，误导后续开发把 legacy 代码当成现役依赖。

## What Changes
- 明确区分现役 LLM 代码与 legacy LLM 封装代码。
- 保留现役链路：`QwenOmniAgent`、前端润色器、主聊天生成链路依赖的模块。
- 将 `AgentFactory`、OpenAI/DeepSeek 旧 Agent 封装及其 JSON guard/schema 辅助模块迁移到明确的 legacy 目录。
- 调整测试与文档，使其与新目录结构一致。
- 清理会误导业务开发的顶层导出与目录布局。

## Impact
- Affected specs: 无（内部结构清理，不改变对外功能语义）
- Affected code:
  - `llm/agent_factory.py`
  - `llm/openai_agent.py`
  - `llm/openai_agent_tools.py`
  - `llm/deepseek_agent.py`
  - `llm/deepseek_agent_tools.py`
  - `util/deepseek_json_guard.py`
  - `util/openai_json_guard.py`
  - `util/openai_json_schema.py`
  - `llm/__init__.py`
  - `test/llm_invoke_test/*`
  - 相关文档与说明文件
