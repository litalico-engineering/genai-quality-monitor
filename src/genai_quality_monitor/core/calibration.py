"""キャリブレーション（設計 3-10）。人が thumbs_down を付けた評価を、Judge の採点と並べる。"""

from __future__ import annotations

from datetime import date
from typing import Sequence

from .aggregation import THUMBS_DOWN, _ensure_single_product
from .models import EvaluationWithFeedback, FeedbackRecord, ThumbsDownRow


def build_thumbs_down_rows(
    records: Sequence[EvaluationWithFeedback], start: date, end: date
) -> tuple[ThumbsDownRow, ...]:
    """期間内で thumbs_down が1つ以上付いた評価を一覧にする。判定（「高い」の閾値）はしない。

    並びは 調整後スコアの高い順 → 止める前の値の高い順（None は最後）→ trace_id の昇順。
    Judge が高く付けたのに人が悪いとしたものが上に来る（D-15）。
    """
    _ensure_single_product(records)  # P8

    # 評価ごとの thumbs_down（idempotency_key で重複を除く）
    listed: list[tuple[EvaluationWithFeedback, list[FeedbackRecord]]] = []
    for record in records:
        if not start <= record.evaluation.target_date_jst <= end:
            continue
        downs = _unique_thumbs_down(record.feedbacks)
        if downs:
            listed.append((record, downs))

    # 同じ thumbs_down が一覧の何行に付いているか（D-37）
    rows_per_key: dict[str, int] = {}
    for _, downs in listed:
        for f in downs:
            rows_per_key[f.idempotency_key] = rows_per_key.get(f.idempotency_key, 0) + 1

    rows = [_row(record, downs, max(rows_per_key[f.idempotency_key] for f in downs)) for record, downs in listed]
    rows.sort(key=lambda r: r.trace_id)
    rows.sort(key=lambda r: (r.adjusted_score_unclamped is not None, r.adjusted_score_unclamped or 0.0), reverse=True)
    rows.sort(key=lambda r: r.adjusted_score, reverse=True)
    return tuple(rows)


def _unique_thumbs_down(feedbacks: Sequence[FeedbackRecord]) -> list[FeedbackRecord]:
    seen: dict[str, FeedbackRecord] = {}
    for f in feedbacks:
        if f.rating == THUMBS_DOWN:
            seen.setdefault(f.idempotency_key, f)
    return list(seen.values())


def _row(record: EvaluationWithFeedback, downs: list[FeedbackRecord], shared: int) -> ThumbsDownRow:
    e = record.evaluation
    # コメントは人間評価の日時の古い順 → idempotency_key の昇順（D-24・D-25 R4）。None は入れない（D-23）。
    ordered = sorted(downs, key=lambda f: (f.timestamp_utc, f.idempotency_key))
    return ThumbsDownRow(
        target_date=e.target_date_jst,
        product_id=e.product_id,  # レポート生成がほかの入力と同じプロダクトかを確かめる（D-74）
        trace_id=e.trace_id,
        message_id=e.message_id,
        adjusted_score=e.adjusted_score,
        adjusted_score_unclamped=e.adjusted_score_unclamped,
        hard_gate_triggered=e.hard_gate_triggered,
        qc_scores=dict(e.qc_scores),
        qc_reasons=dict(e.qc_reasons),
        comments=tuple(f.comment for f in ordered if f.comment),
        shared_feedback_rows=shared,
    )
