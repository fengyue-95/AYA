## 1. 边界收口
- [ ] 1.1 识别现役 LLM 模块与 legacy LLM 模块，确定迁移清单。
- [ ] 1.2 创建 `llm/legacy/` 命名空间，并迁移 `AgentFactory`、OpenAI/DeepSeek 旧 Agent 封装。
- [ ] 1.3 将 `util/deepseek_json_guard.py`、`util/openai_json_guard.py`、`util/openai_json_schema.py` 迁入 legacy 命名空间。
- [ ] 1.4 调整 `llm/__init__.py`，移除对 legacy 工厂的默认导出。

## 2. 引用与文档更新
- [ ] 2.1 更新仓库内旧 import 路径到新 legacy 路径。
- [ ] 2.2 更新 `test/llm_invoke_test/` 与相关说明文档。
- [ ] 2.3 清理会误导业务开发的目录说明或注释。

## 3. 验证
- [ ] 3.1 验证现役 `QwenOmniAgent` 与聊天主链路相关模块导入不受影响。
- [ ] 3.2 验证 legacy 相关定点测试/示例仍能导入运行。
- [ ] 3.3 执行 OpenSpec 校验与必要的定点回归。
