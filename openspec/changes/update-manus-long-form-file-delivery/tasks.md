## 1. 实现
- [ ] 1.1 修改 `agent-execution` spec，补充长文本交付与 invalid decision 诊断要求。
- [ ] 1.2 修改 `manus-orchestration` spec，补充默认文件工具暴露要求。
- [ ] 1.3 为聊天 prompt bundle 默认注入 `file_write`、`file_read`、`file_list`。
- [ ] 1.4 修改 `manus/llm_client.py`，约束长文本任务优先写文件，并增加运行时自动落文件兜底。
- [ ] 1.5 为 `InvalidStepDecision` 增加原始输出诊断 metadata 与日志。
- [ ] 1.6 补测试并回归验证。
