## 1. Implementation
- [x] 新增本地工具 `create_pptx`（`tool/local/ppt_tool.py`）。
- [x] 支持 `.pptx` 输出路径标准化、覆盖控制、模板输入与幻灯片内容映射。
- [x] 对接会话作用域文件存储与 generated file 事件上报。
- [x] 在依赖缺失时返回可诊断错误，不影响工具加载流程。

## 2. Tests
- [x] 新增 `test/tool/ppt_tool_test.py` 覆盖依赖缺失与参数校验。
- [x] 新增会话作用域下 PPT 生成成功测试（依赖存在时执行）。
- [x] 更新工具注册表测试，验证 `create_pptx` 已被动态加载。
