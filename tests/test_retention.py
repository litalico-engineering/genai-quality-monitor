"""purge_cutoffs の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の PC（det 既定値: retention_years 1・pool_retention_days 90）。
消すこと自体はアダプタの仕事なので、ここでは基準日の値だけを確かめる。
"""

from __future__ import annotations

import unittest
from datetime import date, timedelta

from genai_quality_monitor.core.models import DetectionConfig
from genai_quality_monitor.core.retention import purge_cutoffs

DET = DetectionConfig()


class PurgeCutoffsTest(unittest.TestCase):
    def test_pc01_evaluations_feedbacks_alerts_are_same_date_one_year_ago(self) -> None:
        cut = purge_cutoffs(date(2026, 11, 27), DET)
        self.assertEqual(cut.evaluations, date(2025, 11, 27))
        self.assertEqual(cut.feedbacks, date(2025, 11, 27))
        self.assertEqual(cut.alerts, date(2025, 11, 27))

    def test_pc02_benchmark_pool_is_ninety_days_ago(self) -> None:
        self.assertEqual(purge_cutoffs(date(2026, 11, 27), DET).benchmark_pool, date(2026, 8, 29))

    def test_pc03_leap_day_one_year_ago_is_feb_28(self) -> None:
        self.assertEqual(purge_cutoffs(date(2028, 2, 29), DET).evaluations, date(2027, 2, 28))

    def test_pc04_march_1_in_leap_year_one_year_ago_is_march_1(self) -> None:
        self.assertEqual(purge_cutoffs(date(2028, 3, 1), DET).evaluations, date(2027, 3, 1))

    def test_pc05_feb_28_one_year_ago_is_feb_28_even_over_leap_year(self) -> None:
        self.assertEqual(purge_cutoffs(date(2029, 2, 28), DET).evaluations, date(2028, 2, 28))

    def test_pc06_ninety_days_counted_in_days_across_leap_year(self) -> None:
        self.assertEqual(purge_cutoffs(date(2028, 3, 1), DET).benchmark_pool, date(2027, 12, 2))

    def test_pc07_pool_cutoff_equals_sample_pool_since(self) -> None:
        today = date(2026, 11, 27)
        base_date = today - timedelta(days=1)
        since = base_date - timedelta(days=DET.pool_retention_days - 1)  # 3-13-5 の sample_pool(since=…)
        self.assertEqual(since, date(2026, 8, 29))
        self.assertEqual(purge_cutoffs(today, DET).benchmark_pool, since)


if __name__ == "__main__":
    unittest.main()
