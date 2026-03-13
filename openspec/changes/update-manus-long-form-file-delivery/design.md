## 背景
Manus 当前把白盒 step decision 的 `final_answer` 同时承担“步骤完成信号”和“最终正文载体”两种职责。对长文本任务，这种设计不稳定：严格 JSON 很容易因为超长正文、换行、转义字符而失效。

## 目标
- 长文档类任务优先交付文件，而不是把整篇正文塞进 `final_answer`。
- 不改变当前 `final_answer` 作为 LLM 步骤唯一成功终态的语义。
- 当 step decision 非法时，留下足够的原始诊断信息。

## 非目标
- 不在 planner 阶段绑定具体工具。
- 不引入新的 evaluator/corrector 或自动 replan。
- 不改变前端展示协议。

## 设计决策
### 1. 默认暴露基础文件工具
在聊天 prompt bundle 默认工具集中加入 `file_write`、`file_read`、`file_list`。这样无论 prompt 模板是否显式声明，文档类任务都具备最基本的文件交付能力。

### 2. 提示词先约束，运行时再兜底
先在 step decision prompt 中明确要求：
- 长文档、白皮书、报告、方案、文章、大纲等长文本交付，不要直接放入 `final_answer`
- 若可用 `file_write`，应先写文件，再返回简短收口说明

但仅靠 prompt 不够稳，因此在 `bounded_react` 的 `final_answer` 分支增加运行时兜底：
- 如果当前 `final_answer` 明显是长文本正文，且 `file_write` 可用
- 运行时自动调用 `file_write` 落盘
- 最终步骤输出改为简短完成提示

### 3. 文件命名策略
运行时为自动落盘生成会话作用域内的相对路径，默认写入 `deliverables/` 目录，并基于步骤目标生成稳定文件名。默认使用 `.md` 扩展名。

### 4. InvalidStepDecision 诊断
新增一次性决策尝试结构，保留：
- 原始模型输出文本
- 提取出的 JSON payload（若有）
- 失败类型（模型调用异常 / 非 JSON / payload 不合法）
- 失败细节

当运行时返回 `InvalidStepDecision` 时，把这些信息裁剪后挂到 `ExecutionResult.metadata`，并记录日志。

## 风险与权衡
- 自动落盘会让部分本可直接展示的长答案转成“文件 + 简短说明”，但这更符合长文本交付场景，也更稳定。
- 默认注入文件工具会增加工具 catalog 体积，但增量很小，且能显著提升交付闭环能力。

## 迁移
- 不涉及数据库和前端协议迁移。
- 旧 prompt 模板无需变更即可受益于默认文件工具注入。
