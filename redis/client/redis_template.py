"""Redis 模板操作：基础 CRUD + 常见复杂数据结构。

包含：
- String（KV）CRUD
- Set
- ZSet
- Hash
- Bitmap
"""
from __future__ import annotations

from typing import Iterable, Mapping

import redis


class RedisTemplate:
    """Redis 操作模板（基于 redis-py）。"""

    def __init__(self, client: redis.Redis) -> None:
        """初始化模板。

        参数：
        - client: redis.Redis 实例
        """
        self.client = client

    # =========================
    # String / KV CRUD
    # =========================
    def kv_set(self, key: str, value: str, ex_seconds: int | None = None) -> bool:
        """写入/更新一个字符串键值。

        参数示例：
        - key: "user:19950617:profile"
        - value: "{\"name\":\"aya\"}"
        - ex_seconds: 3600（可选，过期秒）
        """
        return bool(self.client.set(key, value, ex=ex_seconds))

    def kv_get(self, key: str) -> str | None:
        """读取一个字符串键值。"""
        return self.client.get(key)

    def kv_delete(self, *keys: str) -> int:
        """删除一个或多个 key，返回删除数量。"""
        return int(self.client.delete(*keys))

    def kv_exists(self, key: str) -> bool:
        """判断 key 是否存在。"""
        return bool(self.client.exists(key))

    # =========================
    # Set
    # =========================
    def set_add(self, key: str, *members: str) -> int:
        """向 Set 添加成员，返回新增数量。"""
        return int(self.client.sadd(key, *members))

    def set_members(self, key: str) -> list[str]:
        """获取 Set 全部成员。"""
        return list(self.client.smembers(key))

    def set_remove(self, key: str, *members: str) -> int:
        """从 Set 移除成员，返回移除数量。"""
        return int(self.client.srem(key, *members))

    def set_contains(self, key: str, member: str) -> bool:
        """判断成员是否在 Set 中。"""
        return bool(self.client.sismember(key, member))

    # =========================
    # ZSet
    # =========================
    def zset_add(self, key: str, mapping: Mapping[str, float]) -> int:
        """向 ZSet 添加/更新成员分数，返回新增数量。

        参数示例：
        - mapping: {"alice": 95.5, "bob": 88}
        """
        return int(self.client.zadd(key, mapping))

    def zset_range(
        self,
        key: str,
        start: int = 0,
        end: int = -1,
        with_scores: bool = True,
        desc: bool = False,
    ) -> list[tuple[str, float] | str]:
        """按分数范围获取成员。"""
        return list(
            self.client.zrange(
                key, start, end, withscores=with_scores, desc=desc
            )
        )

    def zset_rank(self, key: str, member: str, desc: bool = False) -> int | None:
        """获取成员排名（从 0 开始）。"""
        if desc:
            return self.client.zrevrank(key, member)
        return self.client.zrank(key, member)

    def zset_remove(self, key: str, *members: str) -> int:
        """移除 ZSet 成员，返回移除数量。"""
        return int(self.client.zrem(key, *members))

    # =========================
    # Hash
    # =========================
    def hash_set(
        self,
        key: str,
        field: str | None = None,
        value: str | None = None,
        mapping: Mapping[str, str] | None = None,
    ) -> int:
        """设置 Hash 字段值。

        参数示例：
        - field/value: ("name", "aya")
        - mapping: {"name":"aya","age":"28"}
        """
        if mapping is not None:
            return int(self.client.hset(key, mapping=mapping))
        if field is None or value is None:
            raise ValueError("hash_set 需要 field/value 或 mapping")
        return int(self.client.hset(key, field, value))

    def hash_get(self, key: str, field: str) -> str | None:
        """读取 Hash 指定字段。"""
        return self.client.hget(key, field)

    def hash_getall(self, key: str) -> dict[str, str]:
        """读取 Hash 全部字段。"""
        return dict(self.client.hgetall(key))

    def hash_delete(self, key: str, *fields: str) -> int:
        """删除 Hash 字段，返回删除数量。"""
        return int(self.client.hdel(key, *fields))

    # =========================
    # Bitmap
    # =========================
    def bitmap_set(self, key: str, offset: int, value: bool) -> int:
        """设置 bitmap 位，返回旧值(0/1)。"""
        return int(self.client.setbit(key, offset, 1 if value else 0))

    def bitmap_get(self, key: str, offset: int) -> int:
        """获取 bitmap 位值(0/1)。"""
        return int(self.client.getbit(key, offset))

    def bitmap_count(self, key: str, start: int | None = None, end: int | None = None) -> int:
        """统计 bitmap 中为 1 的位数。"""
        return int(self.client.bitcount(key, start, end))

    def bitmap_and(self, dest_key: str, *keys: str) -> int:
        """对多个 bitmap 执行 AND，结果写入 dest_key，返回结果字节长度。"""
        return int(self.client.bitop("AND", dest_key, *keys))

    def bitmap_or(self, dest_key: str, *keys: str) -> int:
        """对多个 bitmap 执行 OR，结果写入 dest_key，返回结果字节长度。"""
        return int(self.client.bitop("OR", dest_key, *keys))

    def bitmap_xor(self, dest_key: str, *keys: str) -> int:
        """对多个 bitmap 执行 XOR，结果写入 dest_key，返回结果字节长度。"""
        return int(self.client.bitop("XOR", dest_key, *keys))
