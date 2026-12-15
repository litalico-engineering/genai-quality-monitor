"""重複排除用の冪等性キー。

ADR 0001（EventBridge の at-least-once 配信への対策）に合わせ、
`trace_id` + `timestamp` で同一イベントとみなす。本番では DynamoDB の
Conditional Write でこのキーの存在をチェックする。

- 種別ごとに別の Ingest（Ingest-LLM-Events / Ingest-feedback）で重複排除される
  ため、キーの先頭に event_type を付けて種別間で衝突しないようにする
- feedback は `trace_id` が null になり得る（正本スキーマ上）。その場合は
  `product_id` + `message_id` を代わりに使う（ADR に記載がないため要確認）
- judge_result（モック用の暫定イベント）は `evaluated_at` を timestamp とみなす
- timestamp は RFC 3339 として読み、UTC の `Z` 付きにそろえてから使う（`+09:00` と `Z` の表記ゆれ対策）。
  小数秒は全桁を残す（D-86）
- ID の形は確かめない（契約スキーマの検証が受け持つ: D-94）。キーに入れる ID は `%` → `%25`、`#` → `%23`、
  `/` → `%2F` の順で置き換える。区切りの `#`・`/` が値に入っても、別のイベントが同じキーにならないため（D-94）
"""

from __future__ import annotations

from typing import Any, Mapping

from .models import EventType
from .timeutil import normalize_utc_iso

class IdempotencyKeyError(ValueError):
    """冪等性キーを作るための項目が足りない・不正。"""


def _present(value: Any) -> bool:
    """項目がある（None でも空文字でもない）か。"""
    return value is not None and value != ""


def _require_id(value: Any, name: str) -> str:
    if not _present(value):
        raise IdempotencyKeyError(f"{name} がありません")
    if not isinstance(value, str):
        raise IdempotencyKeyError(f"{name} が文字列ではありません（値: {value!r}）")
    # % を先に置き換える。置き換えの後に現れる % と元の % を区別するため（D-94）
    return value.replace("%", "%25").replace("#", "%23").replace("/", "%2F")


def _normalize_ts(value: Any, name: str) -> str:
    if not _present(value):
        raise IdempotencyKeyError(f"{name} がありません")
    try:
        return normalize_utc_iso(value)
    except ValueError as e:
        # 文字列でない値・RFC 3339 の形でない値・範囲の外の日時をまとめて扱う（D-85）。
        # 文言は固定し、Python の例外メッセージは付けない（3-15）。値は repr() で書く（D-25 U4）。
        raise IdempotencyKeyError(f"{name} が不正な日時です（値: {value!r}）") from e


def compute_idempotency_key(event_type: str, payload: Mapping[str, Any]) -> str:
    if event_type == EventType.JUDGE_RESULT:
        trace_id = _require_id(payload.get("trace_id"), "trace_id")
        ts = _normalize_ts(payload.get("evaluated_at"), "evaluated_at")
        return f"{event_type}#{trace_id}#{ts}"

    identity = payload.get("identity")
    if not isinstance(identity, Mapping):
        raise IdempotencyKeyError("identity がありません")
    ts = _normalize_ts(payload.get("timestamp"), "timestamp")
    trace_id = identity.get("trace_id")
    if event_type == EventType.FEEDBACK and not _present(trace_id):
        product_id = _require_id(identity.get("product_id"), "identity.product_id")
        message_id = _require_id(identity.get("message_id"), "identity.message_id")
        return f"{event_type}#{product_id}/{message_id}#{ts}"
    return f"{event_type}#{_require_id(trace_id, 'identity.trace_id')}#{ts}"
