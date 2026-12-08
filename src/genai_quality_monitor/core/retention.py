"""保持期間の削除の基準日（設計 3-12 の purge_cutoffs）。"""

from __future__ import annotations

from datetime import date, timedelta

from .models import DetectionConfig, PurgeCutoffs

# 1年を 366 日で数える。2/29 をまたいでも、1年分（365 日か 366 日）を必ず残すため（D-81）。
DAYS_PER_RETENTION_YEAR = 366


def purge_cutoffs(today: date, cfg: DetectionConfig) -> PurgeCutoffs:
    """評価・人間評価・アラートは today − 366 × retention_years 日、テストセットは today − pool_retention_days。

    各リポジトリは「この日より前」を消すので、前日（基準日）から数えて、評価・人間評価・アラートは
    366 × retention_years 日分、テストセットは pool_retention_days 日分が残る（D-81）。
    テストセットの基準日は、前日（基準日）から回帰の件を選ぶ起点と同じ日になる（D-46）。
    today は cli が決める日付で、日数・年数は Config の検証で保証されているので確かめない（D-48）。
    """
    retained_from = today - timedelta(days=DAYS_PER_RETENTION_YEAR * cfg.retention_years)
    return PurgeCutoffs(
        evaluations=retained_from,
        feedbacks=retained_from,
        alerts=retained_from,
        benchmark_pool=today - timedelta(days=cfg.pool_retention_days),
    )
