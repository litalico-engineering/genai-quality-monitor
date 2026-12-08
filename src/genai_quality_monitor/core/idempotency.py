"""重複排除用の冪等性キー。

ADR 0001（EventBridge の at-least-once 配信への対策）に合わせ、
`trace_id` + `timestamp` で同一イベントとみなす。本番では DynamoDB の
Conditional Write でこのキーの存在をチェックする。

- 種別ごとに別の Ingest（Ingest-LLM-Events / Ingest-feedback）で重複排除される
  ため、キーの先頭に event_type を付けて種別間で衝突しないようにする
- feedback は `trace_id` が null になり得る（正本スキーマ上）。その場合は
  `product_id` + `message_id` を代わりに使う（ADR に記載がないため要確認）
- judge_result（モック用の暫定イベント）は `evaluated_at` を timestamp とみなす
- timestamp は UTC の ISO 8601 に正規化してから使う（`+09:00` と `Z` の表記ゆれ対策）
"""

from __future__ import annotations

from typing import Any, Mapping

from .models import EventType
from .timeutil import parse_utc, to_utc_iso


class IdempotencyKeyError(ValueError):
    """冪等性キーを作るための項目が足りない・不正。"""


def _present(value: Any) -> bool:
    """項目がある（None でも空文字でもない）か。"""
    return value is not None and value != ""


def _require(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise IdempotencyKeyError(f"{name} がありません")
    return value


def _normalize_ts(value: Any, name: str) -> str:
    if not _present(value):
        raise IdempotencyKeyError(f"{name} がありません")
    if not isinstance(value, str):
        # 値はあるので「ありません」ではなく「不正な日時」にする（D-85）。
        raise IdempotencyKeyError(f"{name} が不正な日時です（値: {value!r}）")
    try:
        return to_utc_iso(parse_utc(value))
    except (ValueError, OverflowError) as e:
        # UTC にすると 1〜9999 年の外に出る日時は OverflowError になる。読み込みを止めないよう同じ扱いにする（D-85）。
        # 文言は固定し、Python の例外メッセージは付けない（3-15）。値は repr() で書く（D-25 U4）。
        raise IdempotencyKeyError(f"{name} が不正な日時です（値: {value!r}）") from e


def compute_idempotency_key(event_type: str, payload: Mapping[str, Any]) -> str:
    if event_type == EventType.JUDGE_RESULT:
        trace_id = _require(payload.get("trace_id"), "trace_id")
        ts = _normalize_ts(payload.get("evaluated_at"), "evaluated_at")
        return f"{event_type}#{trace_id}#{ts}"

    identity = payload.get("identity")
    if not isinstance(identity, Mapping):
        raise IdempotencyKeyError("identity がありません")
    ts = _normalize_ts(payload.get("timestamp"), "timestamp")
    trace_id = identity.get("trace_id")
    if event_type == EventType.FEEDBACK and not trace_id:
        product_id = _require(identity.get("product_id"), "identity.product_id")
        message_id = _require(identity.get("message_id"), "identity.message_id")
        return f"{event_type}#{product_id}/{message_id}#{ts}"
    return f"{event_type}#{_require(trace_id, 'identity.trace_id')}#{ts}"
