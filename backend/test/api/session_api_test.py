from __future__ import annotations

import pathlib
import sys
import uuid
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import session as session_api


def test_create_session_uses_authenticated_user_without_db_side_effect() -> None:
    payload = session_api.CreateSessionRequest(user_id=19950617)
    result = session_api.create_session(payload, current_user=SimpleNamespace(id=7))
    assert result.user_id == 7
    assert isinstance(result.session_id, str)
    # 必须是合法 UUID；该接口不应依赖 DB。
    uuid.UUID(result.session_id)
