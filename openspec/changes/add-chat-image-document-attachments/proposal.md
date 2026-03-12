# Change: Add Chat Image and Document Attachments

## Why
当前聊天链路只接受纯文本消息，前端输入区不能上传附件，后端 HTTP / WebSocket 协议也只有 `role + content`。这意味着用户即使有图片或文档，也无法在对话里直接让模型理解。

项目中已经具备两块可复用能力：
- 会话作用域文件存储与下载接口
- Qwen 全模态 Agent（支持图片/音频输入）

但这些能力还没有接入主聊天链路。为了先落地最有价值、实现边界最清晰的能力，本次只做“图片 + 文档附件”输入，不扩展到视频和语音。

## What Changes
- 新增聊天附件上传接口，将用户上传的图片和文档保存到会话作用域目录。
- 扩展 `/api/chat` 与 `/api/ws/manus-run` 的消息协议，支持结构化 `parts` / `attachments`，并保持纯文本老协议兼容。
- 更新前端输入区，支持文件选择与剪贴板图片粘贴两种图片输入方式。
- 新增附件感知的聊天预处理与模型路由：
  - 图片附件走多模态模型链路。
  - 文档附件走文本提取与裁剪后注入上下文。
  - 图片 + 文档混合输入时，图片进入多模态输入，文档以提取文本进入上下文。
- 在消息持久化与历史回放中保存附件元数据，保证刷新页面或回看会话时仍能看到已发送附件。
- 更新前端输入区，支持选择、预览、移除并发送图片和文档附件。

## Impact
- Affected specs: `chat-attachments` (new)
- Affected code:
  - `frontend/src/App.template.html`
  - `frontend/src/App.logic.ts`
  - `api/chat.py`
  - `api/manus_ws.py`
  - `api/files.py`
  - `api/message.py`
  - `service/chat/chat.py`
  - `service/chat/llm_generation.py`
  - `service/common/session_file_store.py`
  - new attachment parsing / routing helpers under `service/chat/`
- Dependencies:
  - likely add lightweight document parsing deps for PDF / DOCX
- Compatibility:
  - 现有纯文本请求继续可用
  - 本次不要求替换所有 DeepSeek 文本流量；仅附件请求走附件感知链路
