## Context
当前主聊天协议在 HTTP 和 WebSocket 两条入口上都只支持 `content: string`。前端发送逻辑也只会把文本拼成 `messages` 数组发送。后端虽然已经有会话文件目录与下载接口，但没有上传入口，也没有“用户附件”这一概念。

与此同时，代码库里已经存在 `QwenOmniAgent`，可接收图片输入；消息持久化表 `chat_messages` 也提供了 `extra_info JSON` 扩展位。这意味着第一版可以不改表结构，先把附件能力接到现有协议与消息历史上。

## Goals
- 允许用户在聊天输入区添加图片和文档附件，并与文本一起发送。
- 允许用户直接从剪贴板粘贴图片到聊天输入区并作为附件发送。
- 让图片附件真正进入模型理解链路，而不仅仅是作为下载文件存在。
- 让支持的文档附件先解析为文本，再进入模型上下文。
- 在消息历史中保留附件元数据，支持刷新和会话回放。
- 保持现有纯文本请求和无附件会话行为不变。

## Non-Goals
- 不支持视频和语音输入。
- 不在本次做扫描版 PDF / 图片内文字的 OCR。
- 不把所有聊天请求统一切换到全模态模型。
- 不为任意二进制文件提供“原生理解”；不支持的文档类型只做上传和元数据展示。

## Proposed Architecture

### 1. Upload-first attachment flow
前端在用户点击发送前，先把本地文件上传到新的附件上传接口。附件来源可以是：

- 文件选择器选择的本地文件
- 剪贴板中的图片二进制（paste image）

服务端将文件保存到会话作用域目录下的上传子目录，并返回标准化附件元数据：

- `attachment_id`
- `session_id`
- `name`
- `mime_type`
- `size`
- `kind` (`image` / `document`)
- `relative_path`
- `download_url`

上传目录与当前 generated files 分开，避免混淆“用户输入附件”和“模型生成文件”。

对于剪贴板图片，前端应从 `paste` 事件读取 `ClipboardItem/File`，转成 `File` 后复用同一上传流程，而不是单独定义第二套传输协议。

### 2. Structured message format with compatibility
聊天消息扩展为兼容双格式：

- 旧格式：`{ role, content }`
- 新格式：`{ role, content, parts, attachments }`

其中：
- `content` 继续保留，作为纯文本回显与兼容字段
- `parts` 表示顺序化消息片段，至少支持：
  - `text`
  - `image_attachment`
  - `document_attachment`
- `attachments` 表示去重后的附件元数据列表，便于持久化与前端渲染

若请求只传 `content`，服务端自动构造一个文本 part，行为与现在一致。

### 3. Attachment preprocessing
在进入主聊天生成前，先解析最近一条用户消息中的附件：

- 图片附件：
  - 校验文件仍位于会话目录内
  - 传给多模态模型链路，优先使用本地文件路径而非前端 base64
- 文档附件：
  - 根据 MIME / 扩展名选择解析器
  - 第一版支持：
    - `text/plain`
    - `text/markdown`
    - `application/pdf`
    - `application/vnd.openxmlformats-officedocument.wordprocessingml.document`
    - 可安全按文本读取的 `json/yaml/csv`
  - 对提取文本做大小裁剪，生成稳定的附件上下文块

不支持的文档类型允许上传，但不会进入模型理解链路；服务端会在回答里明确告知“文件已上传，但当前暂不支持解析该类型”。

### 4. Model routing strategy
无附件请求保持现状，继续走现有文本模型路径。

有附件时按以下规则路由：
- 仅图片：走多模态模型链路
- 仅文档：走文本模型链路，但在用户消息前拼接提取后的文档上下文
- 图片 + 文档：走多模态模型链路，并把文档提取文本附加到用户文本中

这要求聊天生成层新增一个“附件感知入口”，而不是全局替换 provider。

### 5. Persistence and replay
`chat_messages.content` 继续保存用户原始文本；附件元数据与结构化 parts 放在 `extra_info` 中，例如：

```json
{
  "run_id": "xxx",
  "parts": [...],
  "attachments": [...],
  "attachment_summary": {
    "image_count": 1,
    "document_count": 2
  }
}
```

历史消息接口返回 `attachments` 与必要的 `parts` 摘要，前端据此恢复聊天记录中的附件卡片。

## API and Validation Notes
- 附件上传需要限制：
  - 单文件大小
  - 单次消息附件数量
  - 允许的 MIME / 扩展名
- 对剪贴板图片，服务端仍按普通图片上传校验，不信任前端声明的来源类型。
- 发送聊天请求时，附件必须引用当前 `session_id` 下的有效文件，防止跨会话路径注入。
- 图片和文档的校验逻辑应集中在服务端，不信任前端传来的 `mime_type` 与 `kind`。

## Dependencies
- PDF text extraction: `pypdf`
- DOCX text extraction: `python-docx`

若某依赖缺失，服务端应给出明确错误，而不是静默忽略附件。

## Risks
- 大文档可能造成提示词膨胀，需要强制裁剪与摘要上限。
- 图片与文档混合输入会让生成链路分叉，若直接散落到现有 `generate_answer()` / `generate_answer_with_tools()` 中，后续维护成本会升高。
- 若前端仅上传但不与消息强绑定，容易产生孤儿文件；因此上传返回的附件 ID 必须在发送消息时明确引用。
