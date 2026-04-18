"""Qwen 全模态 Agent 封装（OpenAI 兼容接口）。

功能概述：
- 支持文本 / 音频多模态输出（modalities=["text","audio"]）
- 支持流式输出（stream=True）
- 支持自定义 system_prompt / user_prompt / messages

环境变量（建议放在 .env）：
- QWEN_API_KEY：Qwen API Key
- QWEN_BASE_URL：Qwen OpenAI 兼容接口地址
- QWEN_MODEL：默认模型名称（如 "qwen3-omni-flash"）
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Optional
import base64
import mimetypes
from pathlib import Path

from dotenv import load_dotenv
from backend.service.common.langfuse_integration import build_langfuse_kwargs, get_openai_client_class

load_dotenv()


class QwenOmniAgent:
    """Qwen 全模态调用封装。

    说明：
    - 默认采用流式输出（Qwen 全模态接口通常要求 stream=True）
    - 若只需文本输出，可将 modalities=["text"]
    - 音频参数 audio 支持 voice / format 等字段
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        modalities: List[str] | None = None,
        audio: Dict[str, Any] | None = None,
        stream: bool = True,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream_options: Dict[str, Any] | None = None,
        session_id: str | None = None,
        user_id: str | int | None = None,
    ) -> None:
        """初始化 QwenOmniAgent。

        参数说明（示例）：
        - model：模型名称，例如 "qwen3-omni-flash"。
        - api_key：API Key，默认读取环境变量 QWEN_API_KEY。
        - base_url：OpenAI 兼容接口地址（新加坡/北京域名不同），默认读取 QWEN_BASE_URL。
        - modalities：输出模态，示例 ["text"] 或 ["text", "audio"]。
        - audio：音频参数，例如 {"voice": "Cherry", "format": "wav"}。
        - stream：是否流式输出（Qwen 全模态通常要求 True）。
        - temperature：采样温度，可选。
        - max_tokens：最大输出 tokens，可选。
        - stream_options：流式配置，例如 {"include_usage": True}。
        - session_id / user_id：Langfuse 追踪上下文，可选。
        """
        self.model = model or os.getenv("QWEN_MODEL", "qwen3-omni-flash")
        self.api_key = api_key or os.getenv("QWEN_API_KEY")
        self.base_url = base_url or os.getenv("QWEN_BASE_URL")

        if not self.api_key:
            raise ValueError("QWEN_API_KEY is not set")
        if not self.base_url:
            raise ValueError("QWEN_BASE_URL is not set")

        self.modalities = modalities or ["text"]
        self.audio = audio or {"voice": "Cherry", "format": "wav"}
        self.stream = stream
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.stream_options = stream_options or {"include_usage": True}
        self.session_id = str(session_id or "").strip() or None
        self.user_id = str(user_id).strip() if user_id is not None else None

        openai_client_cls = get_openai_client_class()
        self.client = openai_client_cls(api_key=self.api_key, base_url=self.base_url)

    def _build_request_extra_params(self, extra_params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        """Merge request-level extra params with Langfuse tracing metadata."""
        merged: Dict[str, Any] = dict(extra_params or {})
        langfuse_kwargs = build_langfuse_kwargs(
            session_id=self.session_id,
            user_id=self.user_id,
            name="Qwen-generation",
            extra_metadata={
                "llm_provider": "qwen",
                "llm_model": self.model,
                "llm_modalities": ",".join(self.modalities),
            },
        )
        if not langfuse_kwargs:
            return merged

        langfuse_metadata = langfuse_kwargs.get("metadata")
        request_metadata = merged.get("metadata")
        if isinstance(langfuse_metadata, dict):
            combined_metadata = dict(langfuse_metadata)
            if isinstance(request_metadata, dict):
                combined_metadata.update(request_metadata)
            merged["metadata"] = combined_metadata
        elif isinstance(request_metadata, dict):
            merged["metadata"] = dict(request_metadata)

        for key, value in langfuse_kwargs.items():
            if key == "metadata":
                continue
            merged.setdefault(key, value)
        return merged

    @staticmethod
    def _build_messages(
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """构造消息列表。

        说明：
        - 优先使用 messages（完全自定义）
        - 否则使用 system_prompt + user_prompt 组合
        """
        if messages is not None:
            return messages
        built: List[Dict[str, Any]] = []
        if system_prompt:
            built.append({"role": "system", "content": system_prompt})
        if user_prompt:
            built.append({"role": "user", "content": user_prompt})
        return built

    @staticmethod
    def _encode_file_to_data_url(path: str) -> str:
        """将本地文件编码为 data URL（用于图片/音频输入）。"""
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(f"文件不存在: {path}")
        mime, _ = mimetypes.guess_type(str(file_path))
        if not mime:
            # 兜底为二进制流
            mime = "application/octet-stream"
        raw = file_path.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{b64}"

    @classmethod
    def _build_multimodal_user_content(
        cls,
        *,
        text: str | None = None,
        image_urls: List[str] | None = None,
        image_paths: List[str] | None = None,
        image_data: List[Dict[str, Any]] | None = None,
        audio_inputs: List[Dict[str, Any]] | None = None,
    ) -> List[Dict[str, Any]]:
        """构建多模态 user content。

        参数说明（示例）：
        - text: 纯文本输入
        - image_urls: 远程图片 URL 列表，例如 ["https://.../demo.png"]
        - image_paths: 本地图片路径列表，例如 ["./demo.png"]
        - image_data: 直接传 data_url 或 base64，例如：
          {"url": "data:image/png;base64,...."} 或 {"data": "...", "mime": "image/png"}
        - audio_inputs: 音频输入（OpenAI 兼容格式），例如：
          {"data": "<base64>", "format": "wav"}
        """
        parts: List[Dict[str, Any]] = []
        if text:
            parts.append({"type": "text", "text": text})

        if image_urls:
            for url in image_urls:
                parts.append({"type": "image_url", "image_url": {"url": url}})

        if image_paths:
            for path in image_paths:
                data_url = cls._encode_file_to_data_url(path)
                parts.append({"type": "image_url", "image_url": {"url": data_url}})

        if image_data:
            for item in image_data:
                if "url" in item:
                    parts.append({"type": "image_url", "image_url": {"url": item["url"]}})
                elif "data" in item:
                    mime = item.get("mime", "image/png")
                    data_url = f"data:{mime};base64,{item['data']}"
                    parts.append({"type": "image_url", "image_url": {"url": data_url}})

        if audio_inputs:
            for audio in audio_inputs:
                # OpenAI 兼容输入格式：input_audio
                parts.append(
                    {
                        "type": "input_audio",
                        "input_audio": {
                            "data": audio["data"],
                            "format": audio.get("format", "wav"),
                        },
                    }
                )

        return parts

    def stream_invoke(
        self,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        extra_params: Dict[str, Any] | None = None,
    ) -> Iterable[Any]:
        """流式调用，直接返回 OpenAI SDK 的 stream 迭代器。"""
        payload = {
            "model": self.model,
            "messages": self._build_messages(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                messages=messages,
            ),
            "modalities": self.modalities,
            "stream": True,
            "stream_options": self.stream_options,
        }
        if "audio" in self.modalities:
            payload["audio"] = self.audio
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        payload.update(self._build_request_extra_params(extra_params))

        return self.client.chat.completions.create(**payload)

    def invoke(
        self,
        *,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        extra_params: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """调用并聚合输出。

        返回结构：
        - text: 聚合后的文本输出
        - audio: 收集到的音频片段（原样存储）
        - usage: 用量信息（如有）
        """
        if not self.stream:
            payload = {
                "model": self.model,
                "messages": self._build_messages(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    messages=messages,
                ),
                "modalities": self.modalities,
                "stream": False,
            }
            if "audio" in self.modalities:
                payload["audio"] = self.audio
            if self.temperature is not None:
                payload["temperature"] = self.temperature
            if self.max_tokens is not None:
                payload["max_tokens"] = self.max_tokens
            payload.update(self._build_request_extra_params(extra_params))

            resp = self.client.chat.completions.create(**payload)
            text = resp.choices[0].message.content if resp.choices else ""
            return {"text": text or "", "audio": None, "usage": getattr(resp, "usage", None)}

        text_parts: List[str] = []
        audio_parts: List[Any] = []
        usage = None
        stream_iter = self.stream_invoke(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            messages=messages,
            extra_params=extra_params,
        )
        for chunk in stream_iter:
            if not getattr(chunk, "choices", None):
                usage = getattr(chunk, "usage", None)
                continue
            delta = chunk.choices[0].delta
            content = getattr(delta, "content", None)
            if content:
                text_parts.append(content)
            audio = getattr(delta, "audio", None)
            if audio is not None:
                audio_parts.append(audio)

        return {
            "text": "".join(text_parts),
            "audio": audio_parts if audio_parts else None,
            "usage": usage,
        }

    def invoke_multimodal(
        self,
        *,
        system_prompt: str | None = None,
        user_text: str | None = None,
        image_urls: List[str] | None = None,
        image_paths: List[str] | None = None,
        image_data: List[Dict[str, Any]] | None = None,
        audio_inputs: List[Dict[str, Any]] | None = None,
        extra_params: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """多模态输入封装（文本 + 图片 + 音频输入）。

        说明：
        - 优先用于“文本+图片”的视觉理解场景
        - 如果只传文本，会退化为普通文本输入
        """
        user_content = self._build_multimodal_user_content(
            text=user_text,
            image_urls=image_urls,
            image_paths=image_paths,
            image_data=image_data,
            audio_inputs=audio_inputs,
        )
        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_content})
        return self.invoke(messages=messages, extra_params=extra_params)

    def stream_invoke_multimodal(
        self,
        *,
        system_prompt: str | None = None,
        user_text: str | None = None,
        image_urls: List[str] | None = None,
        image_paths: List[str] | None = None,
        image_data: List[Dict[str, Any]] | None = None,
        audio_inputs: List[Dict[str, Any]] | None = None,
        extra_params: Dict[str, Any] | None = None,
    ) -> Iterable[Any]:
        """多模态输入封装（流式）。"""
        user_content = self._build_multimodal_user_content(
            text=user_text,
            image_urls=image_urls,
            image_paths=image_paths,
            image_data=image_data,
            audio_inputs=audio_inputs,
        )
        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_content})
        return self.stream_invoke(messages=messages, extra_params=extra_params)


__all__ = ["QwenOmniAgent"]
