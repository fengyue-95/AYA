"""Redis 模板操作测试用例（可直接运行）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# 通过文件路径动态加载 redis 目录下的模块，避免包名冲突与 IDE 误报
ROOT = Path(__file__).resolve().parents[2]
REDIS_DIR = ROOT / "redis"


def _load_module(module_name: str, file_name: str):
    file_path = REDIS_DIR / file_name
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载模块: {file_path}")
    module = importlib.util.module_from_spec(spec)
    # dataclass 等会通过 sys.modules 获取模块信息，需提前注册
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


redis_client_mod = _load_module("redis_client_mod", "redis_client.py")
redis_template_mod = _load_module("redis_template_mod", "redis_template.py")

create_redis_client = redis_client_mod.create_redis_client
RedisTemplate = redis_template_mod.RedisTemplate


def main() -> None:
    client = create_redis_client()
    tpl = RedisTemplate(client)

    print("=== KV CRUD ===")
    tpl.kv_set("test:kv", "value", ex_seconds=30)
    print("get ->", tpl.kv_get("test:kv"))
    print("exists ->", tpl.kv_exists("test:kv"))
    print("delete ->", tpl.kv_delete("test:kv"))

    print("=== Set ===")
    tpl.set_add("test:set", "a", "b", "c")
    print("members ->", tpl.set_members("test:set"))
    print("contains b ->", tpl.set_contains("test:set", "b"))
    print("remove b ->", tpl.set_remove("test:set", "b"))

    print("=== ZSet ===")
    tpl.zset_add("test:zset", {"alice": 95.5, "bob": 88.0, "carl": 72.3})
    print("range desc ->", tpl.zset_range("test:zset", desc=True))
    print("rank alice ->", tpl.zset_rank("test:zset", "alice", desc=True))

    print("=== Hash ===")
    tpl.hash_set("test:hash", mapping={"name": "aya", "age": "28"})
    print("get name ->", tpl.hash_get("test:hash", "name"))
    print("all ->", tpl.hash_getall("test:hash"))
    print("delete age ->", tpl.hash_delete("test:hash", "age"))

    print("=== Bitmap ===")
    tpl.bitmap_set("test:bm", 1, True)
    tpl.bitmap_set("test:bm", 7, True)
    print("bit(1) ->", tpl.bitmap_get("test:bm", 1))
    print("count ->", tpl.bitmap_count("test:bm"))
    tpl.bitmap_or("test:bm:or", "test:bm")
    print("or count ->", tpl.bitmap_count("test:bm:or"))


if __name__ == "__main__":
    main()
