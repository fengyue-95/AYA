## 1. Implementation
- [x] 1.1 扩展 `create_pptx` 支持 `image_path` 与 `images[]` 输入。
- [x] 1.2 增加图片路径解析、坐标参数解析与插图逻辑。
- [x] 1.3 增加从 `content_blocks` 提取图片路径的兼容逻辑。
- [x] 1.4 更新工具 schema 文档字段。

## 2. Tests
- [x] 2.1 新增“本地图片成功插入”测试。
- [x] 2.2 新增“图片路径不存在时返回错误”测试。
- [x] 2.3 运行受影响测试并确保通过。

## 3. Validation
- [x] 3.1 运行 `openspec validate add-ppt-image-support --strict --no-interactive`。
