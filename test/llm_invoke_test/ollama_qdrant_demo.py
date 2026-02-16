#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Ollama 向量化 + Qdrant 写入与检索 Demo（中文注释版）。

功能：
1) 使用 Ollama embedding 模型将文本向量化
2) 写入 Qdrant 指定 collection
3) 用同一向量进行相似检索
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Tuple

from dotenv import load_dotenv


def _http_json(method: str, url: str, data: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """发送 HTTP 请求并返回 JSON（仅用标准库）。"""
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)
        raise ValueError(f"HTTP {exc.code} error: {detail}") from exc


def _get_ollama_embedding(base_url: str, model: str, text: str) -> List[float]:
    """调用 Ollama /api/embeddings 获取向量。"""
    url = f"{base_url.rstrip('/')}/api/embeddings"
    payload = {"model": model, "prompt": text}
    resp = _http_json("POST", url, payload)
    # Ollama 标准返回：{"embedding":[...]}
    if "embedding" in resp:
        return resp["embedding"]
    # 兼容部分实现：{"data":[{"embedding":[...]}]}
    if "data" in resp and resp["data"]:
        return resp["data"][0]["embedding"]
    raise ValueError(f"Unexpected Ollama response: {resp}")


def _get_qdrant_collection_info(qdrant_url: str, collection: str) -> Dict[str, Any]:
    """获取 Qdrant collection 信息。"""
    info_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"
    return _http_json("GET", info_url)


def _parse_vector_config(info: Dict[str, Any]) -> Tuple[int, str | None, str | None]:
    """解析 Qdrant collection 向量配置，返回 (size, distance, vector_name)。"""
    vectors = (
        info.get("result", {})
        .get("config", {})
        .get("params", {})
        .get("vectors")
    )
    if not vectors:
        raise ValueError(f"Qdrant collection config missing vectors: {info}")

    # 单向量配置：{"size": 768, "distance": "Cosine"}
    if isinstance(vectors, dict) and "size" in vectors:
        return int(vectors["size"]), vectors.get("distance"), None

    # 多向量配置：{"text": {"size": 768, "distance": "Cosine"}, ...}
    if isinstance(vectors, dict):
        name, cfg = next(iter(vectors.items()))
        if isinstance(cfg, dict) and "size" in cfg:
            return int(cfg["size"]), cfg.get("distance"), str(name)

    raise ValueError(f"Unsupported vectors config: {vectors}")


def _create_qdrant_collection(
    qdrant_url: str,
    collection: str,
    dim: int,
    distance: str,
) -> Tuple[int, str, str | None]:
    """创建 Qdrant collection（兼容不同版本的创建格式）。"""
    create_url = f"{qdrant_url.rstrip('/')}/collections/{collection}"

    # 规范化 distance
    dist = distance.strip()
    if dist.lower() == "cosine":
        dist = "Cosine"
    elif dist.lower() == "dot":
        dist = "Dot"
    elif dist.lower() in ("euclid", "euclidean"):
        dist = "Euclid"

    # 1) 单向量格式（默认）
    payload_single = {"vectors": {"size": dim, "distance": dist}}
    try:
        _http_json("PUT", create_url, payload_single)
        return dim, dist, None
    except ValueError as exc:
        last_err = str(exc)

    # 2) 命名向量格式（部分版本/配置要求）
    payload_named = {"vectors": {"default": {"size": dim, "distance": dist}}}
    try:
        _http_json("PUT", create_url, payload_named)
        return dim, dist, "default"
    except ValueError as exc:
        raise ValueError(
            f"创建 collection 失败，请检查 Qdrant 版本或配置。\n"
            f"尝试单向量格式失败：{last_err}\n"
            f"尝试命名向量格式失败：{exc}"
        ) from exc


def _ensure_qdrant_collection(
    qdrant_url: str,
    collection: str,
    dim: int,
    distance: str,
) -> Tuple[int, str | None, str | None]:
    """确保 Qdrant collection 存在，不存在则创建，并返回向量配置。"""
    try:
        info = _get_qdrant_collection_info(qdrant_url, collection)
        size, dist, name = _parse_vector_config(info)
        if size != dim:
            raise ValueError(
                f"Collection '{collection}' 向量维度不一致：已有 {size}，当前 {dim}。"
            )
        if dist and dist.lower() != distance.lower():
            raise ValueError(
                f"Collection '{collection}' 距离类型不一致：已有 {dist}，当前 {distance}。"
            )
        return size, dist, name
    except ValueError as exc:
        if "HTTP 404" not in str(exc):
            raise

    return _create_qdrant_collection(qdrant_url, collection, dim, distance)


def _qdrant_upsert(
    qdrant_url: str,
    collection: str,
    point_id: int,
    vector: List[float],
    payload: Dict[str, Any],
    vector_name: str | None = None,
) -> None:
    """向 Qdrant 写入向量。"""
    url = f"{qdrant_url.rstrip('/')}/collections/{collection}/points?wait=true"

    # 1) PointsList 结构（新版本常用）
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    body_list = {"points": [{"id": point_id, "vector": vector_field, "payload": payload}]}

    # 2) PointsBatch 结构（部分版本需要 ids/vectors/payloads）
    if vector_name:
        vectors_batch: Any = {vector_name: [vector]}
    else:
        vectors_batch = [vector]
    body_batch = {"ids": [point_id], "vectors": vectors_batch, "payloads": [payload]}

    try:
        _http_json("PUT", url, body_list)
        return
    except ValueError as exc:
        msg = str(exc)
        if "missing field `ids`" not in msg:
            # 非 schema 错误，直接抛出
            raise

    # fallback: PointsBatch
    _http_json("PUT", url, body_batch)


def _qdrant_search(
    qdrant_url: str,
    collection: str,
    vector: List[float],
    limit: int = 3,
    vector_name: str | None = None,
) -> Dict[str, Any]:
    """在 Qdrant 中按向量相似度检索。"""
    url = f"{qdrant_url.rstrip('/')}/collections/{collection}/points/search"
    vector_field: Any = vector if not vector_name else {vector_name: vector}
    body = {"vector": vector_field, "limit": limit, "with_payload": True}
    return _http_json("POST", url, body)


def main() -> None:
    load_dotenv()

    # 读取配置
    ollama_url = os.getenv("OLLAMA_EMBED_BASE_URL")
    ollama_model = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")
    qdrant_url = os.getenv("QDRANT_URL")
    collection = os.getenv("QDRANT_COLLECTION", "AGA")
    distance = os.getenv("QDRANT_DISTANCE", "Cosine")

    if not ollama_url:
        raise ValueError("OLLAMA_EMBED_BASE_URL is not set")
    if not qdrant_url:
        raise ValueError("QDRANT_URL is not set")

    # 准备文本
    text = "这是一个向量化与检索的测试文本。"
    large_text = "面试官问，你设计了一个agent的系统，执行多步任务的过程中，某一步失败了，你怎么处理？你是不是上来就说加异常处理，设置最大重试次数，重试3次还失败，就返回错误信息给用户，这个思路有没有问题？没有，这是工程基本功，但问题在于这是传统软件的错误处理思路，你把它原封不动搬到A的系统上，只解决了最简单的那一类故障。面试官想考的是，你有没有意识到agent的失败和传统软件的失败在本质上就不是一回事。如果你只达到重试加兜底，坦白说是不够的。A阵的失败为什么不一样？传统软件的失败是显性的，接口超时，参数校验，不过数据库连不上，系统会抛出一个明确的异常，你能捕获它，知道哪里出了问题。但A阵的失败很多时候是隐性的，LLM返回了一个格式完美的Jason，没有任何报错，但他选错了工具，或者他调用了正确的工具但传了错误的参数，再或者，他前三步都对了，第四步基于前面的结果做了一个错误的推理。这些失败没有异常，没有报错，系统层面一切正常，但任务就是完成的不对。所以A键的失败分两大类，一类是系统级的显性失败，比如工具调用超时返回格式解析出错，另一类是语义级的隐性失败，比如推理方向走偏，进入死循环，选错工具。两类失败的检测方式和恢复策略完全不同。显性失败不要盲目重试，要带着错误信息重试。先说简单的工具调用返回了错误，或者LLM输出了无法解析的格式。对传统软件来说，重试就是把同样的请求再发一次，但对agent来说，盲目重试几乎没用。LLM是非确定性的，但它的错误往往有模式，如果。他这次生成了错误的格式，下次用同样的prompt大概率还是错的。正确的做法是把错误信息反馈给LLM，告诉他你上一次的输出是什么，解析报了什么错，请你修正。LLM有自我纠正的能力，它能读懂错误信息并调整输出。这是A阵的系统和传统系统最根本的区别。你的计算引擎能理解自然语言描述的错误，并参与自身的错误恢复，传统软件做不到这一点，那隐性失败呢？你怎么发现agent走偏了？这才是真正难的部分。Agent没有报错，但他在错误的方向上越走越远。最典型的情况有三种，第一种，死循环，A键的反复调用同一个工具，或者在两个状态之间来回震荡。比如他查了一次数据库，没拿到想要的结果，然后换了个关键词，又查一次，还是不满意，又换一个，无限循环下去。检测方法很直接，记录每一步的action，如果连续很多步的工具调用和参数高度相似，就触发中断。第二种方向偏离agent理解错了用户意图，从第二步开始就走上了一条完全错误的路径，后面的每一步逻辑上都自洽，但整条链路就是在解决一个错误的问题。这种情况。况，单靠规则很难检测，更可靠的做法是引入自我反思机制，每隔几步让agent的暂停下来，回顾自己的执行历史，评估当前方向是否还和原始目标一致。如果偏了，不是在当前路径上修补，而是回滚到某个检查点重新规划。第三种上下文溢出，多部任务的执行历史越积越长，把上下文窗口撑满了，A的开始丢失早期的关键信息，后面的决策质量急剧下降，但系统层面没有任何报错。应对策略是对执行历史做摘要压缩，不要把每一步的完整输入输出都塞在上下文。而是定期把历史压缩成一段摘要，保留关键信息，释放上下文空间。还有一个技巧是设置检查点，别从头来，从上一个正确的地方来。这一点很多人忽略。传统软件的重试是无状态的，同一个请求再发一次就行，但agent的多步任务是有状态的，每一步都依赖前面的结果。如果第5步失败了，你让agent从第一步重新开始，前4步的计算全部浪费，浪费的是token，是延迟，是钱。正确的做法是在每一步保存checkpoint文件，记录当前的状态以获取的中间结果，以调用的工具。失败的时候回滚到最近的一个有效检查点，从那里开始尝试不同的路径，而不是从零开始，这和游戏存档是一个逻辑，你不会每次死了都从第一关重新打，最后一点是兜底策略，不是所有失败都值得恢复，这也是很多人不愿意面对的现实，有些失败恢复的成本比失败本身还高，AJ的重试了三次，每次都消耗几千头，肯延迟累积到十几秒，结果还是不对。这时候最理智的测。却不是继续重试，而是快速失败，把已经拿到的部分结果返回给用户，同时说明哪一步没有完成。比如用户让agent帮忙做一个竞品分析，Agent成功获取了3个竞品的数据，但第4个竞品的数据源挂了，与其卡死在第4个上反复重试，不如先把3个竞品的分析结果返回，标注第4个数据获取失败。再严重一点的情况，Agent完全走偏了，自动恢复无望，就应该触发人工介入，把执行历史和当前状态交给人类审核。这不是系统的失败，这是设计良好的降级策略。所以Agent的失败恢复的完整思路是这样的，首先区分显性失败和隐性失败。显性失败把错误反馈给LLM让他自我纠正，隐性失败靠循环检测、自我反思和上下文管理来识别。恢复手段上用检查点加回滚机制，避免从头开始，用重新规划切换路径，而不是在死路上硬撑，最后设好硬性护栏，最大循环次数、最大token预算、循环检测，这些是不可协商的。安全网当自动恢复的代价超过收益，果断降级，返回部分结果，或者交给人工面试官想听到的不是你会不会加异常。处理，而是你有没有意识到agent系统的错误。处理是一个全新的问题域，因为你的执行引擎能理解语言，能自我反思，能动态调整策略。这既是agent系统的最大优势，也是设计失败恢复时必须利用的核心特性。"
    print("输入文本:", text)

    # 1) 文本向量化
    embedding = _get_ollama_embedding(ollama_url, ollama_model, text)
    print("向量维度:", len(embedding))

    # 2) 确保 collection 存在
    _, _, vector_name = _ensure_qdrant_collection(qdrant_url, collection, len(embedding), distance)

    # 3) 写入向量
    point_id = int(time.time() * 1000)
    _qdrant_upsert(qdrant_url, collection, point_id, embedding, {"text": text}, vector_name)
    print("写入完成, point_id:", point_id)

    # 4) 相似检索
    result = _qdrant_search(qdrant_url, collection, embedding, limit=3, vector_name=vector_name)
    print("检索结果:", json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
