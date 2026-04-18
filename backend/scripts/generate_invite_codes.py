"""Batch-generate invite codes and optionally insert them into MySQL."""
from __future__ import annotations

import argparse
import json
import secrets
import string
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.storage.mysql_dao.auth_dao import InviteCodesDAO
from backend.service.storage.mysql_dao.db import session_scope

ALPHABET = string.ascii_uppercase + string.digits


def build_invite_rows(*, count: int, prefix: str, length: int, max_uses: int) -> list[dict[str, Any]]:
    total = int(count)
    suffix_length = int(length)
    usage_limit = int(max_uses)
    if total <= 0:
        raise ValueError("count must be greater than 0")
    if suffix_length <= 0:
        raise ValueError("length must be greater than 0")
    if usage_limit <= 0:
        raise ValueError("max_uses must be greater than 0")

    normalized_prefix = str(prefix or "").strip().upper()
    rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    while len(rows) < total:
        raw_suffix = "".join(secrets.choice(ALPHABET) for _ in range(suffix_length))
        code = f"{normalized_prefix}-{raw_suffix}" if normalized_prefix else raw_suffix
        if code in seen_codes:
            continue
        seen_codes.add(code)
        rows.append(
            {
                "code": code,
                "max_uses": usage_limit,
                "used_count": 0,
                "status": 1,
            }
        )
    return rows


def insert_invite_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    inserted: list[dict[str, Any]] = []
    with session_scope() as session:
        for row in rows:
            code = str(row.get("code") or "").strip()
            if not code:
                raise ValueError("invite code cannot be empty")
            if InviteCodesDAO.get_by_code(session, code) is not None:
                raise ValueError(f"invite code already exists: {code}")
            entity = InviteCodesDAO.create(
                session,
                code=code,
                max_uses=int(row.get("max_uses", 1) or 1),
                used_count=int(row.get("used_count", 0) or 0),
                status=int(row.get("status", 1) or 1),
            )
            inserted.append(
                {
                    "id": int(entity.id),
                    "code": entity.code,
                    "max_uses": int(entity.max_uses),
                    "used_count": int(entity.used_count),
                    "status": int(entity.status),
                }
            )
    return inserted


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate invite codes for AYA auth registration")
    parser.add_argument("--count", type=int, required=True, help="number of invite codes to generate")
    parser.add_argument("--max-uses", type=int, required=True, help="fixed max usage limit per code")
    parser.add_argument("--prefix", type=str, default="AYA", help="optional invite code prefix")
    parser.add_argument("--length", type=int, default=8, help="random suffix length")
    parser.add_argument("--dry-run", action="store_true", help="print invite rows without inserting them")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    rows = build_invite_rows(
        count=args.count,
        prefix=args.prefix,
        length=args.length,
        max_uses=args.max_uses,
    )
    payload = rows if args.dry_run else insert_invite_rows(rows)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
