"""キャリブレーション（設計 3-10）。人が thumbs_down を付けた評価を、Judge の採点と並べる。"""

from __future__ import annotations

from datetime import date
from typing import Mapping, Sequence

from .aggregation import THUMBS_DOWN, ensure_single_product, select_feedbacks
from .models import EvaluationWithFeedback, FeedbackRecord, ThumbsDownRow


def build_thumbs_down_rows(
    records: Sequence[EvaluationWithFeedback], start: date, end: date
) -> tuple[ThumbsDownRow, ...]:
    """期間内で thumbs_down が1つ以上付いた評価を一覧にする。判定（「高い」の閾値）はしない。

    並びは 調整後スコアの高い順 → 止める前の値の高い順（None は最後）→ trace_id の昇順。
    Judge が高く付けたのに人が悪いとしたものが上に来る（D-15）。
    """
    ensure_single_product(records)  # P8
    # 同じ回答の人間評価は、日次集計と同じ規則で1件だけ見る（D-64）。期間の外の評価に付いたものも含めて選ぶ
    chosen = select_feedbacks(records)

    # 評価ごとの thumbs_down（idempotency_key で重複を除く）
    listed: list[tuple[EvaluationWithFeedback, list[FeedbackRecord]]] = []
    for record in records:
        if not start <= record.evaluation.target_date_jst <= end:
            continue
        downs = _chosen_thumbs_down(record.feedbacks, chosen)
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


def _chosen_thumbs_down(
    feedbacks: Sequence[FeedbackRecord], chosen: Mapping[tuple[str, str], FeedbackRecord]
) -> list[FeedbackRecord]:
    """D-64 で選ばれた人間評価のうち thumbs_down のもの。人間評価が評価と結び付いていれば、多くて1件。"""
    seen: dict[str, FeedbackRecord] = {}
    for f in feedbacks:
        if f.rating == THUMBS_DOWN and chosen.get((f.product_id, f.message_id)) == f:
            seen.setdefault(f.idempotency_key, f)
    return list(seen.values())


def _row(record: EvaluationWithFeedback, downs: list[FeedbackRecord], shared: int) -> ThumbsDownRow:
    e = record.evaluation
    # コメントは人間評価の日時の古い順 → idempotency_key の昇順（D-24・D-25 R4）。
    # None・空文字・空白だけのものはコメントが無いとみなして入れない（D-23・D-91）。
    # D-64 の後は多くて1件。結び付けの前提が崩れて複数あっても、入力の順で結果が変わらないよう並べておく（D-90）。
    ordered = sorted(downs, key=lambda f: (f.timestamp_utc, f.idempotency_key))
    return ThumbsDownRow(
        target_date=e.target_date_jst,
        product_id=e.product_id,  # レポート生成がほかの入力と同じプロダクトかを確かめる（D-74）
        trace_id=e.trace_id,
        message_id=e.message_id,
        adjusted_score=e.adjusted_score,
        adjusted_score_unclamped=e.adjusted_score_unclamped,
        hard_gate_triggered=e.hard_gate_triggered,
        qc_scores=e.qc_scores,  # 読み取り専用に写すのは ThumbsDownRow（D-93）
        qc_reasons=e.qc_reasons,
        comments=tuple(f.comment for f in ordered if f.comment is not None and f.comment.strip()),
        shared_feedback_rows=shared,
    )
