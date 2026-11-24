from __future__ import annotations

from datetime import date
from typing import Protocol, Sequence

from ..core.models import EvaluationWithFeedback, FeedbackRecord


class FeedbackRepository(Protocol):
    """人間評価フィードバック。スコアには混ぜず、評価とは結合して参照するだけ。"""

    def save(self, record: FeedbackRecord) -> bool:
        """保存して True。同じ idempotency_key が既にあれば保存せず False。"""
        ...

    def list_by_date_range(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[FeedbackRecord]: ...

    def list_evaluations_with_feedback(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[EvaluationWithFeedback]:
        """評価（target_date_jst が期間内）に product_id + message_id で人間評価を結合して返す。

        人間評価のない評価も含める（LEFT JOIN 相当）。
        """
        ...

    def purge_before(self, cutoff: date) -> int:
        """target_date_jst が cutoff より前のフィードバックを削除し、削除件数を返す（ADR: メタデータ1年保持）。"""
        ...
