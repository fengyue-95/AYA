# Change: Add Local Image Search and Download Tools

## Why
当前任务链路生成 PPT 时需要联网获取配图，但本地工具集中缺少标准化的图库检索与图片下载能力，导致流程只能绕行脚本命令，稳定性和可观测性不足。

## What Changes
- 新增本地工具 `search_images`，支持按关键词从 `pexels/unsplash/pixabay` 检索图片元数据。
- 新增本地工具 `download_image`，支持按 URL 下载图片到会话作用域目录并上报 generated file。
- 统一返回结构（作者、来源链接、尺寸、下载地址），便于任务链路直接消费。
- 对缺失 API Key、非法 provider、HTTP 失败、非图片内容等场景提供可诊断错误。

## Impact
- Affected specs: `local-tools`
- Affected code: `tool/local/image_tool.py`, `test/tool/image_tool_test.py`, `test/tool/tool_loader_test.py`, `.env.example`, `docker-compose.yml`
