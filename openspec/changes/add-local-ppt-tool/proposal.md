# Change: Add Local PPTX Generation Tool

## Why
当前本地工具集中缺少“生成可编辑 PPT 文件”的能力，任务执行需要额外依赖人工或外部服务，无法形成完整自动化链路。

## What Changes
- 新增本地工具 `create_pptx`，支持根据结构化输入生成 `.pptx` 文件。
- 支持会话作用域文件路径解析，自动回传下载链接与生成文件事件。
- 支持可选封面（title/subtitle）、正文、bullet 列表、讲者备注、模板文件输入。
- 增加单元测试覆盖依赖缺失、参数校验、会话作用域生成成功路径。

## Impact
- Affected specs: `local-tools`
- Affected code: `tool/local/ppt_tool.py`, `test/tool/ppt_tool_test.py`, `test/tool/tool_loader_test.py`, `requirements.txt`
