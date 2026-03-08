## 1. Implementation
- [ ] 1.1 新增本地工具模块 `tool/local/image_tool.py`，实现 `search_images` 与 `download_image`。
- [ ] 1.2 支持 Pexels/Unsplash/Pixabay 检索、统一结果映射与 API Key 校验。
- [ ] 1.3 支持会话作用域下载落盘与 generated file 事件上报。
- [ ] 1.4 增加输入参数校验与网络异常错误兜底。

## 2. Tests
- [ ] 2.1 新增 `test/tool/image_tool_test.py` 覆盖 key 缺失、检索成功、下载成功、非图片拒绝。
- [ ] 2.2 更新工具注册表测试，验证新工具被动态加载。
- [ ] 2.3 执行 pytest 验证新增与受影响测试通过。

## 3. Validation
- [ ] 3.1 运行 `openspec validate add-local-image-tools --strict --no-interactive`。
