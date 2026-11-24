from __future__ import annotations

from typing import Protocol


class IngestLedger(Protocol):
    """取り込み済みイベントの台帳。trace_id + timestamp の冪等性キーで重複計上を防ぐ（本番は DynamoDB Conditional Write）。"""

    def mark_ingested(self, idempotency_key: str, event_type: str) -> bool:
        """未取り込みなら記録して True、取り込み済みなら何もせず False を返す。"""
        ...

    def is_ingested(self, idempotency_key: str) -> bool: ...
