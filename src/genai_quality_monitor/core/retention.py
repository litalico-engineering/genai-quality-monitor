"""保持期間の削除の基準日（設計 3-12 の purge_cutoffs）。"""

from __future__ import annotations

from datetime import date, timedelta

from .models import DetectionConfig, PurgeCutoffs


def purge_cutoffs(today: date, cfg: DetectionConfig) -> PurgeCutoffs:
    """評価・人間評価・アラートは retention_years 年前の同じ日付、テストセットは today − pool_retention_days。

    年はカレンダーで数える（365日で数えない）。2/29 の n 年前が閏年でなければ 2/28 にする。
    テストセットの基準日は、前日（基準日）から回帰の件を選ぶ起点と同じ日になる（D-46）。
    today は cli が決める日付で、日数・年数は Config の検証で保証されているので確かめない（D-48）。
    """
    years_ago = _years_before(today, cfg.retention_years)
    return PurgeCutoffs(
        evaluations=years_ago,
        feedbacks=years_ago,
        alerts=years_ago,
        benchmark_pool=today - timedelta(days=cfg.pool_retention_days),
    )


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 2/29 の行き先が閏年でない
        return day.replace(year=day.year - years, day=28)
