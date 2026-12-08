"""日次集計（設計 3-7）。[A] 基準日・[B] 基準日〜6日前・[C] 1〜7日前・[D] 7〜13日前（window=7 のとき）。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Iterable, Sequence

from .errors import CoreInputError, CoreInputErrorCode
from .models import DailyAggregate, DayStats, EvaluationWithFeedback, FeedbackRecord, WindowStats

THUMBS_DOWN = "thumbs_down"


def discover_products(records: Sequence[EvaluationWithFeedback]) -> tuple[str, ...]:
    """データに含まれる product_id を重複なく昇順で返す。"""
    return tuple(sorted({r.evaluation.product_id for r in records}))


def daily_stats(records: Sequence[EvaluationWithFeedback], day: date) -> DayStats:
    """1日分を数える。プロダクトが混ざっていたら CoreInputError(MIXED_PRODUCTS)。

    評価は評価の日付で、人間評価は人間評価の日付で数える。人間評価は渡された評価に
    結合されたものだけを数え、同じ回答への人間評価は1件だけ数える（D-64。_unique_feedbacks）。
    """
    ensure_single_product(records)
    evaluations = [r.evaluation for r in records if r.evaluation.target_date_jst == day]

    # 合計は Decimal(str(値)) で足し、最後に float に戻す（D-54）。
    qc_score_sum: dict[str, Decimal] = {}
    qc_count: dict[str, int] = {}
    for evaluation in evaluations:
        for qc_id, score in evaluation.qc_scores.items():
            # 即0点の評価も含める（どの軸が 0.0 だったかを見せるため）。
            if score is None or not evaluation.qc_eligible.get(qc_id, False):
                continue
            qc_score_sum[qc_id] = qc_score_sum.get(qc_id, Decimal(0)) + Decimal(str(score))
            qc_count[qc_id] = qc_count.get(qc_id, 0) + 1

    feedbacks = _unique_feedbacks(records, day)
    return DayStats(
        date=day,
        eval_count=len(evaluations),
        score_sum=_decimal_sum(e.adjusted_score for e in evaluations),
        hard_gate_count=sum(1 for e in evaluations if e.hard_gate_triggered),
        qc_score_sum={qc_id: float(total) for qc_id, total in qc_score_sum.items()},
        qc_count=qc_count,
        feedback_count=len(feedbacks),
        thumbs_down_count=sum(1 for f in feedbacks if f.rating == THUMBS_DOWN),
        config_versions=tuple(sorted({e.config_version for e in evaluations})),
    )


def window_stats(days: Sequence[DayStats], start: date, end: date) -> WindowStats:
    """期間（両端を含む）の合計と件数を足す。"""
    inside = [stats for stats in days if start <= stats.date <= end]
    return WindowStats(
        start=start,
        end=end,
        eval_count=sum(stats.eval_count for stats in inside),
        score_sum=_decimal_sum(stats.score_sum for stats in inside),
    )


def aggregate_daily(
    records: Sequence[EvaluationWithFeedback], product_id: str, base_date: date, window_days: int
) -> DailyAggregate:
    """[A][B][C][D] と、直近 2×window_days 日の日別集計を作る。

    窓の外の評価は無視する。その評価に付いた人間評価も数えない（日付が窓の中でも）。
    評価が0件でも product_id は引数の値になる。データが引数と違うプロダクトなら
    CoreInputError(PRODUCT_MISMATCH)。混在（MIXED_PRODUCTS）を先に確かめる（D-66）。
    """
    products = ensure_single_product(records)
    if products and products[0] != product_id:
        raise CoreInputError(
            CoreInputErrorCode.PRODUCT_MISMATCH,
            expected=product_id,
            actual=products[0],
            message=f"product_id が一致しません（指定: {product_id}, データ: {products[0]}）",
        )
    first_day = base_date - timedelta(days=2 * window_days - 1)
    in_window = [r for r in records if first_day <= r.evaluation.target_date_jst <= base_date]
    days = tuple(daily_stats(in_window, first_day + timedelta(days=i)) for i in range(2 * window_days))

    def back(n: int) -> date:
        return base_date - timedelta(days=n)

    return DailyAggregate(
        product_id=product_id,
        base_date=base_date,
        a=days[-1],
        b=window_stats(days, back(window_days - 1), base_date),
        c=window_stats(days, back(window_days), back(1)),
        d=window_stats(days, back(2 * window_days - 1), back(window_days)),
        days=days,
    )


def _decimal_sum(values: Iterable[float]) -> float:
    """10進どおりに足す（D-54）。float で足すと 3.0 + 3.03 が 6.029999999999999 になる。"""
    return float(sum((Decimal(str(value)) for value in values), Decimal(0)))


def ensure_single_product(records: Sequence[EvaluationWithFeedback]) -> tuple[str, ...]:
    """1プロダクト分のはずのデータに複数の product_id があれば誤り（P8）。"""
    products = discover_products(records)
    if len(products) > 1:
        raise CoreInputError(
            CoreInputErrorCode.MIXED_PRODUCTS,
            expected=None,
            actual=products,
            message=f"1プロダクト分のデータに複数の product_id が含まれています（{', '.join(products)}）",
        )
    return products


def select_feedbacks(records: Sequence[EvaluationWithFeedback]) -> dict[tuple[str, str], FeedbackRecord]:
    """同じ回答（product_id・message_id）ごとに、数える人間評価を1件だけ選ぶ（D-64）。

    最初の日の中で timestamp_utc が最も新しいもの（同じなら idempotency_key の大きいもの）を採る。
    日をまたいだ付け直しは数えない。同じ人間評価が複数の評価に付いていても1件になる。
    キャリブレーション（3-10）も同じ規則で選ぶので、ここに1つだけ置く。
    """
    chosen: dict[tuple[str, str], FeedbackRecord] = {}
    for record in records:
        for feedback in record.feedbacks:
            answer = (feedback.product_id, feedback.message_id)
            current = chosen.get(answer)
            if current is None or _feedback_order(feedback) > _feedback_order(current):
                chosen[answer] = feedback
    return chosen


def _unique_feedbacks(records: Sequence[EvaluationWithFeedback], day: date) -> list[FeedbackRecord]:
    """day に数える人間評価（D-64 で選んだもののうち、人間評価の日付が day のもの）。"""
    return [feedback for feedback in select_feedbacks(records).values() if feedback.target_date_jst == day]


def _feedback_order(feedback: FeedbackRecord) -> tuple[int, datetime, str]:
    """大きいほうを採る並び。日付は早いほうを優先するので、序数の符号を逆にして比べる。"""
    return (-feedback.target_date_jst.toordinal(), feedback.timestamp_utc, feedback.idempotency_key)
