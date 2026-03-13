# 变更：收敛 Manus 长文本交付与 step decision 诊断

## 为什么
当前 Manus 的白盒 step decision 允许模型把整篇长文档直接塞进 `final_answer`。这会带来两个问题：
- 长文本极易导致 step decision JSON 失效、截断或转义错误，最终表现为 `llm failed to emit a valid step decision`。
- 即使模型成功返回长文本，当前运行时也不会自动落文件，用户拿不到可下载产物。

此外，当前 `InvalidStepDecision` 失败缺少足够诊断信息，无法快速区分是模型调用异常、非 JSON 输出，还是字段结构错误。

## 变更内容
- 为 Manus 聊天运行时默认注入基础文件工具：`file_write`、`file_read`、`file_list`。
- 修改 step decision 提示词：长文档/长文本交付优先先写文件，再返回简短 `final_answer`。
- 在执行层增加兜底：如果模型仍返回了超长 `final_answer`，且存在 `file_write` 工具，则自动将内容落盘为文件，并把步骤结果收口为简短完成提示。
- 为 `InvalidStepDecision` 增加诊断元数据，包括错误类型、错误细节、原始模型输出预览以及解析出的 payload（若存在）。

## 影响
- 影响 spec：`agent-execution`、`manus-orchestration`
- 影响代码：
  - `manus/llm_client.py`
  - `service/chat/chat.py`
  - `test/manus/llm_client_test.py`
  - `test/chat/prompt_assembly_test.py`
