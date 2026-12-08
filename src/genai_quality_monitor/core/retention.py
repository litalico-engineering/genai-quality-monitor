"""保持期間の削除の基準日（設計 3-12 の purge_cutoffs）。"""

from __future__ import annotations

from datetime import date, timedelta

from .errors import CoreInputError, CoreInputErrorCode
from .models import DetectionConfig, PurgeCutoffs

# 1年を 366 日で数える。2/29 をまたいでも、1年分（365 日か 366 日）を必ず残すため（D-81）。
DAYS_PER_RETENTION_YEAR = 366


def purge_cutoffs(today: date, cfg: DetectionConfig) -> PurgeCutoffs:
    """評価・人間評価・アラートは today − 366 × retention_years 日、テストセットは today − pool_retention_days。

    各リポジトリは「この日より前」を消すので、前日（基準日）から数えて、評価・人間評価・アラートは
    366 × retention_years 日分、テストセットは pool_retention_days 日分が残る（D-81）。
    テストセットの基準日は、前日（基準日）から回帰の件を選ぶ起点と同じ日になる（D-46）。
    日数・年数は Config の検証で保証されているので確かめない（D-48）。today が date でなければ
    （時刻付きの datetime も）CoreInputError にする。データを消す基準なので、日付の比べ方が
    ずれて残すはずの日まで消すことを防ぐ（D-84）。
    """
    if type(today) is not date:  # datetime は date の子クラスなので isinstance では弾けない
        raise CoreInputError(
            CoreInputErrorCode.NOT_A_DATE,
            None,
            today,
            f"today は時刻の無い日付（date）で渡してください（値: {today!r}）",
        )
    retained_from = today - timedelta(days=DAYS_PER_RETENTION_YEAR * cfg.retention_years)
    return PurgeCutoffs(
        evaluations=retained_from,
        feedbacks=retained_from,
        alerts=retained_from,
        benchmark_pool=today - timedelta(days=cfg.pool_retention_days),
    )


def pool_since(base_date: date, cfg: DetectionConfig) -> date:
    """回帰の件を選ぶ起点（sample_pool の since）。基準日を含めて pool_retention_days 日分になる。

    purge_cutoffs(基準日の翌日).benchmark_pool と同じ日になり、消える件を回帰に使わず、
    使える件を消さない（D-46・D-82）。
    """
    return base_date - timedelta(days=cfg.pool_retention_days - 1)
