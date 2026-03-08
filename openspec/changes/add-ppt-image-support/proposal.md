# Change: Add Image Embedding Support to Local PPT Tool

## Why
当前 `create_pptx` 仅支持文本内容（标题、正文、bullet、备注），即使任务链路先下载了图片，也无法把图片插入到幻灯片，导致“有图素材但成品无图”。

## What Changes
- 扩展 `create_pptx` 入参，支持 `image_path` 与 `images[]` 两种图片输入。
- 支持从 `content_blocks` 中提取 `type=image` 的路径并插图。
- 增加图片路径校验与错误提示（不存在、非文件、非法参数）。
- 增加自动布局兜底：未显式传坐标时仍可插入图片。
- 增加单测覆盖图片插入成功与无效路径失败场景。

## Impact
- Affected specs: `local-tools`
- Affected code: `tool/local/ppt_tool.py`, `test/tool/ppt_tool_test.py`
