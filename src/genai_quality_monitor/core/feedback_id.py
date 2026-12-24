"""人間フィードバックの重複を見るキー（feedback_id）を計算する。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

# 基盤の取り込みが自分で書き込む項目。届いたイベントの中身ではないので、計算から除く
PLATFORM_OWNED_FIELDS = frozenset({"feedback_id", "expires_at"})


def feedback_id(payload: Mapping[str, Any]) -> str:
    """イベント全体の SHA-256。基盤の functions/ingest.py と同じ値になるように計算する（R2）。"""
    event = {k: v for k, v in payload.items() if k not in PLATFORM_OWNED_FIELDS}
    canonical = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
