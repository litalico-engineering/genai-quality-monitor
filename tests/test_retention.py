"""purge_cutoffs の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の PC（det 既定値: retention_years 1・pool_retention_days 90）。
消すこと自体はアダプタの仕事なので、ここでは基準日の値と、その日から数えて何日分が残るかを確かめる。
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

from genai_quality_monitor.core.errors import CoreInputError, CoreInputErrorCode
from genai_quality_monitor.core.models import DetectionConfig
from genai_quality_monitor.core.retention import pool_since, purge_cutoffs

DET = DetectionConfig()


def _kept_days(today: date, cutoff: date) -> int:
    """「cutoff より前」を消したとき、前日（基準日）から数えて残る日数（両端を含む）。"""
    return (today - timedelta(days=1) - cutoff).days + 1


class PurgeCutoffsTest(unittest.TestCase):
    def test_pc01_evaluations_feedbacks_alerts_are_366_days_ago(self) -> None:
        cut = purge_cutoffs(date(2026, 11, 27), DET)
        self.assertEqual(cut.evaluations, date(2025, 11, 26))
        self.assertEqual(cut.feedbacks, date(2025, 11, 26))
        self.assertEqual(cut.alerts, date(2025, 11, 26))

    def test_pc02_benchmark_pool_is_ninety_days_ago(self) -> None:
        self.assertEqual(purge_cutoffs(date(2026, 11, 27), DET).benchmark_pool, date(2026, 8, 29))

    def test_pc03_over_leap_day_keeps_exactly_one_calendar_year(self) -> None:
        # 基準日 2028-02-29。残るのは 2027-03-01〜2028-02-29 で、2/29 を含むちょうど1年
        self.assertEqual(purge_cutoffs(date(2028, 3, 1), DET).evaluations, date(2027, 3, 1))

    def test_pc04_without_leap_day_keeps_one_year_and_a_day(self) -> None:
        # 基準日 2027-02-28。残るのは 2026-02-28〜2027-02-28 で、1年と1日
        self.assertEqual(purge_cutoffs(date(2027, 3, 1), DET).evaluations, date(2026, 2, 28))

    def test_pc05_today_is_leap_day(self) -> None:
        self.assertEqual(purge_cutoffs(date(2028, 2, 29), DET).evaluations, date(2027, 2, 28))

    def test_pc06_ninety_days_counted_in_days_across_leap_year(self) -> None:
        self.assertEqual(purge_cutoffs(date(2028, 3, 1), DET).benchmark_pool, date(2027, 12, 2))

    def test_pc07_pool_cutoff_equals_pool_since_of_previous_day(self) -> None:
        today = date(2026, 11, 27)
        self.assertEqual(pool_since(date(2026, 11, 26), DET), date(2026, 8, 29))
        self.assertEqual(purge_cutoffs(today, DET).benchmark_pool, date(2026, 8, 29))
        # 日数・日付を変えても、削除の基準日は前日（基準日）から回帰の件を選ぶ起点と同じ日になる
        for days in (1, 30, 90, 365):
            cfg = DetectionConfig(pool_retention_days=days)
            for today in (date(2026, 11, 27), date(2028, 3, 1), date(2029, 1, 1)):
                with self.subTest(days=days, today=today):
                    self.assertEqual(
                        purge_cutoffs(today, cfg).benchmark_pool,
                        pool_since(today - timedelta(days=1), cfg),
                    )

    def test_pc08_always_keeps_366_days_through_leap_years(self) -> None:
        # 閏日を2回（2028-02-29・2032-02-29）含む6年分の毎日で、基準日から数えて 366 日（= 365 日以上）残る
        today = date(2027, 1, 1)
        while today <= date(2032, 12, 31):
            cut = purge_cutoffs(today, DET)
            with self.subTest(today=today):
                self.assertEqual(_kept_days(today, cut.evaluations), 366)
                self.assertEqual(_kept_days(today, cut.feedbacks), 366)
                self.assertEqual(_kept_days(today, cut.alerts), 366)
            today += timedelta(days=1)

    def test_pc09_retention_years_from_config(self) -> None:
        cut = purge_cutoffs(date(2026, 11, 27), DetectionConfig(retention_years=2))
        self.assertEqual(cut.evaluations, date(2024, 11, 25))  # 366 × 2 = 732 日前
        self.assertEqual(cut.feedbacks, date(2024, 11, 25))
        self.assertEqual(cut.alerts, date(2024, 11, 25))

    def test_pc10_pool_retention_days_from_config(self) -> None:
        self.assertEqual(
            purge_cutoffs(date(2026, 11, 27), DetectionConfig(pool_retention_days=30)).benchmark_pool,
            date(2026, 10, 28),
        )

    def test_pc11_pool_since_keeps_pool_retention_days_including_base_date(self) -> None:
        for days in (1, 30, 90):
            base_date = date(2028, 3, 1)
            since = pool_since(base_date, DetectionConfig(pool_retention_days=days))
            with self.subTest(days=days):
                self.assertEqual((base_date - since).days + 1, days)
        self.assertEqual(pool_since(date(2028, 3, 1), DET), date(2027, 12, 3))

    def test_pc12_datetime_today_is_error(self) -> None:
        # datetime は date の子クラスで型ヒントを通るが、時刻付きの基準日は残すはずの日まで消しうる（D-84）
        today = datetime(2026, 11, 27, 9, 30, tzinfo=timezone.utc)
        with self.assertRaises(CoreInputError) as cm:
            purge_cutoffs(today, DET)
        self.assertEqual(cm.exception.code, CoreInputErrorCode.NOT_A_DATE)
        self.assertIsNone(cm.exception.expected)
        self.assertEqual(cm.exception.actual, today)
        self.assertEqual(
            str(cm.exception),
            "today は時刻の無い日付（date）で渡してください"
            "（値: datetime.datetime(2026, 11, 27, 9, 30, tzinfo=datetime.timezone.utc)）",
        )


if __name__ == "__main__":
    unittest.main()
