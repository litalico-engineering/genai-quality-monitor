from __future__ import annotations

from datetime import date
from typing import Protocol, Sequence

from ..core.models import EvaluationRecord


class EvaluationRepository(Protocol):
    """集計用DB（長期保存）の評価結果。"""

    def save(self, record: EvaluationRecord) -> bool:
        """保存して True。同じ trace_id か idempotency_key が既にあれば保存せず False。"""
        ...

    def get(self, trace_id: str) -> EvaluationRecord | None: ...

    def exists_for_message(self, product_id: str, message_id: str) -> bool:
        """その回答（product_id と message_id）の評価が1件でもあれば True（F11・D-34）。"""
        ...

    def list_by_date_range(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[EvaluationRecord]:
        """target_date_jst が start 以上 end 以下の評価を返す（両端を含む）。"""
        ...

    def purge_before(self, cutoff: date) -> int:
        """target_date_jst が cutoff より前の評価を削除し、削除件数を返す（ADR: メタデータ1年保持）。"""
        ...
