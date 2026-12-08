"""discover_products・daily_stats・window_stats・aggregate_daily の単体テスト。

ケースは docs/test/unit_test_aggregation_detection.md の 5-1〜5-4（DP・DS・WS・AG）。
基準日 2026-11-26、window_days = 7。ev・evs・fb・day は tests/core_fixtures.py にある。
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from genai_quality_monitor.core.aggregation import (
    aggregate_daily,
    daily_stats,
    discover_products,
    window_stats,
)
from genai_quality_monitor.core.errors import CoreInputError, CoreInputErrorCode
from genai_quality_monitor.core.models import DayStats

from .core_fixtures import BASE_DATE, d, day, ev, evs, fb

MIXED_MESSAGE = "1プロダクト分のデータに複数の product_id が含まれています（p1, p2）"


class MixedProductsAssertions(unittest.TestCase):
    def assertMixedProducts(self, cm: unittest.case._AssertRaisesContext) -> None:
        error = cm.exception
        self.assertEqual(error.code, CoreInputErrorCode.MIXED_PRODUCTS)
        self.assertIsNone(error.expected)
        self.assertEqual(error.actual, ("p1", "p2"))
        self.assertEqual(str(error), MIXED_MESSAGE)


# --- 5-1. discover_products ---------------------------------------------------


class DiscoverProductsTest(unittest.TestCase):
    def test_dp01_unique_products_in_ascending_order(self) -> None:
        records = [ev(BASE_DATE, 4.0, product_id=p) for p in ("p2", "p1", "p2")]
        self.assertEqual(discover_products(records), ("p1", "p2"))

    def test_dp02_empty_data_gives_empty(self) -> None:
        self.assertEqual(discover_products([]), ())


# --- 5-2. daily_stats（day = 2026-11-26）---------------------------------------


class DailyStatsCountTest(MixedProductsAssertions):
    def test_ds01_counts_sum_hard_gate_daily_score_and_rate(self) -> None:
        records = [ev(BASE_DATE, 3.0), ev(BASE_DATE, 2.5), ev(BASE_DATE, 0.0, hard_gate=True)]
        stats = daily_stats(records, BASE_DATE)
        self.assertEqual(stats.eval_count, 3)
        self.assertAlmostEqual(stats.score_sum, 5.5, places=9)
        self.assertEqual(stats.hard_gate_count, 1)
        self.assertAlmostEqual(stats.daily_score, 1.8333333333, places=9)
        self.assertAlmostEqual(stats.hard_gate_rate, 0.3333333333, places=9)

    def test_ds02_other_days_are_not_counted(self) -> None:
        stats = daily_stats([ev(BASE_DATE, 3.0), ev(d(11, 25), 4.0)], BASE_DATE)
        self.assertEqual(stats.eval_count, 1)
        self.assertAlmostEqual(stats.score_sum, 3.0, places=9)

    def test_ds03_day_without_evaluations_gives_none(self) -> None:
        stats = daily_stats([ev(d(11, 25), 4.0)], BASE_DATE)
        self.assertEqual(stats.eval_count, 0)
        self.assertAlmostEqual(stats.score_sum, 0.0, places=9)
        self.assertIsNone(stats.daily_score)
        self.assertIsNone(stats.hard_gate_rate)

    def test_ds12_mixed_products_are_rejected(self) -> None:
        records = [ev(BASE_DATE, 4.0, product_id="p1"), ev(BASE_DATE, 4.0, product_id="p2")]
        with self.assertRaises(CoreInputError) as cm:
            daily_stats(records, BASE_DATE)
        self.assertMixedProducts(cm)

    def test_ds13_config_versions_are_unique_and_ascending(self) -> None:
        records = [ev(BASE_DATE, 4.0, config_version=v) for v in ("v2", "v1", "v2")]
        self.assertEqual(daily_stats(records, BASE_DATE).config_versions, ("v1", "v2"))

    def test_ds14_day_without_evaluations_has_no_config_versions(self) -> None:
        self.assertEqual(daily_stats([ev(d(11, 25), 4.0)], BASE_DATE).config_versions, ())

    def test_ds15_sum_and_averages_are_decimal_exact(self) -> None:
        records = [ev(BASE_DATE, s, qc={"QC-01": s}) for s in (3.0, 3.03)]
        stats = daily_stats(records, BASE_DATE)
        self.assertEqual(stats.eval_count, 2)
        self.assertEqual(stats.score_sum, 6.03)  # float の和なら 6.029999999999999
        self.assertEqual(stats.daily_score, 3.015)  # float なら 3.0149999999999997
        self.assertEqual(stats.qc_score_sum["QC-01"], 6.03)
        self.assertEqual(stats.qc_average("QC-01"), 3.015)


class DailyStatsQcTest(unittest.TestCase):
    def test_ds04_qc_sum_counts_eligible_qc_only(self) -> None:
        record = ev(
            BASE_DATE, 3.0, qc={"QC-01": 3.0, "QC-02": 2.0}, eligible={"QC-01": True, "QC-02": False}
        )
        stats = daily_stats([record], BASE_DATE)
        self.assertEqual(stats.qc_count.get("QC-01", 0), 1)
        self.assertAlmostEqual(stats.qc_average("QC-01"), 3.0, places=9)
        self.assertEqual(stats.qc_count.get("QC-02", 0), 0)
        self.assertIsNone(stats.qc_average("QC-02"))

    def test_ds05_eligibility_is_per_evaluation_and_none_is_skipped(self) -> None:
        records = [
            ev(BASE_DATE, 3.0, qc={"QC-05": 2.0}, eligible={"QC-05": True}),
            ev(BASE_DATE, 3.0, qc={"QC-05": None}, eligible={"QC-05": False}),
        ]
        stats = daily_stats(records, BASE_DATE)
        self.assertEqual(stats.qc_count.get("QC-05", 0), 1)
        self.assertAlmostEqual(stats.qc_average("QC-05"), 2.0, places=9)

    def test_ds06_hard_gate_evaluations_are_included_in_qc_sum(self) -> None:
        records = [
            ev(BASE_DATE, 0.0, hard_gate=True, qc={"QC-01": 0.0}),
            ev(BASE_DATE, 4.0, qc={"QC-01": 4.0}),
        ]
        stats = daily_stats(records, BASE_DATE)
        self.assertEqual(stats.qc_count.get("QC-01", 0), 2)
        self.assertAlmostEqual(stats.qc_average("QC-01"), 2.0, places=9)


class DailyStatsFeedbackTest(unittest.TestCase):
    def _ds07_records(self) -> list:
        return [ev(d(11, 25), 4.0, feedbacks=[fb("f1", BASE_DATE, "thumbs_down")])]

    def test_ds07_feedback_is_counted_by_its_own_date(self) -> None:
        stats = daily_stats(self._ds07_records(), BASE_DATE)
        self.assertEqual(stats.eval_count, 0)
        self.assertEqual(stats.feedback_count, 1)
        self.assertEqual(stats.thumbs_down_count, 1)

    def test_ds08_feedback_with_other_date_is_not_counted_on_evaluation_day(self) -> None:
        stats = daily_stats(self._ds07_records(), d(11, 25))
        self.assertEqual(stats.eval_count, 1)
        self.assertEqual(stats.feedback_count, 0)
        self.assertIsNone(stats.human_bad_rate)

    def test_ds09_same_feedback_on_two_evaluations_is_counted_once(self) -> None:
        shared = fb("f1", BASE_DATE, "thumbs_down", message_id="m-same")
        records = [
            ev(BASE_DATE, 4.0, message_id="m-same", feedbacks=[shared]),
            ev(BASE_DATE, 3.0, message_id="m-same", feedbacks=[shared]),
        ]
        stats = daily_stats(records, BASE_DATE)
        self.assertEqual(stats.feedback_count, 1)
        self.assertEqual(stats.thumbs_down_count, 1)

    def test_ds10_human_bad_rate_is_down_over_up_plus_down(self) -> None:
        # 4件とも別の回答に付いたもの（同じ回答だと付け直しとして1件になる: D-64）。
        ratings = {"m-down": "thumbs_down", "m-up-0": "thumbs_up", "m-up-1": "thumbs_up", "m-up-2": "thumbs_up"}
        records = [
            ev(BASE_DATE, 4.0, message_id=m, feedbacks=[fb(f"f-{m}", BASE_DATE, r, message_id=m)])
            for m, r in ratings.items()
        ]
        stats = daily_stats(records, BASE_DATE)
        self.assertEqual(stats.feedback_count, 4)
        self.assertAlmostEqual(stats.human_bad_rate, 0.25, places=9)

    def test_ds11_no_feedback_gives_none_bad_rate(self) -> None:
        stats = daily_stats([ev(BASE_DATE, 4.0)], BASE_DATE)
        self.assertEqual(stats.feedback_count, 0)
        self.assertIsNone(stats.human_bad_rate)


class DailyStatsFeedbackChangeTest(unittest.TestCase):
    """同じ回答への付け直し（D-64）。"""

    @staticmethod
    def _at(target: date, hour: int) -> datetime:
        return datetime(target.year, target.month, target.day, hour, tzinfo=timezone.utc)

    def test_ds16_change_on_same_day_counts_only_latest(self) -> None:
        feedbacks = [
            fb("f1", BASE_DATE, "thumbs_up", message_id="m1", at=self._at(BASE_DATE, 9)),
            fb("f2", BASE_DATE, "thumbs_down", message_id="m1", at=self._at(BASE_DATE, 10)),
        ]
        stats = daily_stats([ev(BASE_DATE, 4.0, message_id="m1", feedbacks=feedbacks)], BASE_DATE)
        self.assertEqual(stats.feedback_count, 1)
        self.assertEqual(stats.thumbs_down_count, 1)
        self.assertAlmostEqual(stats.human_bad_rate, 1.0, places=9)

    def test_ds17_change_on_later_day_is_not_counted(self) -> None:
        feedbacks = [
            fb("f1", d(11, 25), "thumbs_up", message_id="m1"),
            fb("f2", BASE_DATE, "thumbs_down", message_id="m1"),
        ]
        records = [ev(d(11, 25), 4.0, message_id="m1", feedbacks=feedbacks)]
        first_day = daily_stats(records, d(11, 25))
        self.assertEqual(first_day.feedback_count, 1)
        self.assertEqual(first_day.thumbs_down_count, 0)
        later_day = daily_stats(records, BASE_DATE)
        self.assertEqual(later_day.feedback_count, 0)
        self.assertIsNone(later_day.human_bad_rate)

    def test_ds18_same_time_takes_larger_key_regardless_of_order(self) -> None:
        same_time = self._at(BASE_DATE, 9)
        up = fb("f-a", BASE_DATE, "thumbs_up", message_id="m1", at=same_time)
        down = fb("f-b", BASE_DATE, "thumbs_down", message_id="m1", at=same_time)
        for order in ([up, down], [down, up]):
            with self.subTest(order=[f.idempotency_key for f in order]):
                stats = daily_stats([ev(BASE_DATE, 4.0, message_id="m1", feedbacks=order)], BASE_DATE)
                self.assertEqual(stats.feedback_count, 1)
                self.assertEqual(stats.thumbs_down_count, 1)


# --- 5-3. window_stats --------------------------------------------------------


class WindowStatsTest(unittest.TestCase):
    def test_ws01_average_is_sum_over_count_not_average_of_daily_averages(self) -> None:
        days = [day(d(11, 20), 1, 4.0), day(d(11, 21), 3, 6.0)]
        stats = window_stats(days, d(11, 20), d(11, 26))
        self.assertEqual(stats.eval_count, 4)
        self.assertAlmostEqual(stats.score_sum, 10.0, places=9)
        self.assertAlmostEqual(stats.average, 2.5, places=9)

    def test_ws02_start_day_is_in_and_day_before_is_out(self) -> None:
        days = [day(d(11, 19), 1, 4.0), day(d(11, 20), 1, 3.0)]
        stats = window_stats(days, d(11, 20), d(11, 26))
        self.assertEqual(stats.eval_count, 1)
        self.assertAlmostEqual(stats.average, 3.0, places=9)

    def test_ws03_end_day_is_in_and_day_after_is_out(self) -> None:
        days = [day(d(11, 26), 1, 1.0), day(d(11, 27), 1, 4.0)]
        stats = window_stats(days, d(11, 20), d(11, 26))
        self.assertEqual(stats.eval_count, 1)
        self.assertAlmostEqual(stats.average, 1.0, places=9)

    def test_ws04_empty_window_gives_none_average(self) -> None:
        stats = window_stats([], d(11, 20), d(11, 26))
        self.assertEqual(stats.eval_count, 0)
        self.assertAlmostEqual(stats.score_sum, 0.0, places=9)
        self.assertIsNone(stats.average)

    def test_ws05_sum_and_average_are_decimal_exact(self) -> None:
        stats = window_stats([day(d(11, 20), 1, 3.0), day(d(11, 21), 1, 3.03)], d(11, 20), d(11, 26))
        self.assertEqual(stats.eval_count, 2)
        self.assertEqual(stats.score_sum, 6.03)
        self.assertEqual(stats.average, 3.015)  # float なら 3.0149999999999997


# --- 5-4. aggregate_daily（基準日 2026-11-26、window_days = 7）------------------


class AggregateDailyWindowTest(unittest.TestCase):
    def test_ag01_a_is_base_date_only(self) -> None:
        result = aggregate_daily([ev(BASE_DATE, 2.0), ev(d(11, 25), 4.0)], "p1", BASE_DATE, 7)
        self.assertEqual(result.a.eval_count, 1)
        self.assertAlmostEqual(result.a.daily_score, 2.0, places=9)

    def test_ag02_b_includes_6_days_before(self) -> None:
        self.assertEqual(aggregate_daily([ev(d(11, 20), 3.0)], "p1", BASE_DATE, 7).b.eval_count, 1)

    def test_ag03_b_excludes_7_days_before(self) -> None:
        self.assertEqual(aggregate_daily([ev(d(11, 19), 3.0)], "p1", BASE_DATE, 7).b.eval_count, 0)

    def test_ag04_c_includes_1_and_7_days_before_but_not_base_date(self) -> None:
        records = [ev(d(11, 19), 3.0), ev(d(11, 25), 1.0), ev(BASE_DATE, 4.0)]
        result = aggregate_daily(records, "p1", BASE_DATE, 7)
        self.assertEqual(result.c.eval_count, 2)
        self.assertAlmostEqual(result.c.average, 2.0, places=9)

    def test_ag05_c_excludes_8_days_before(self) -> None:
        self.assertEqual(aggregate_daily([ev(d(11, 18), 3.0)], "p1", BASE_DATE, 7).c.eval_count, 0)

    def test_ag06_d_includes_7_and_13_days_before_but_not_6(self) -> None:
        records = [ev(d(11, 13), 3.0), ev(d(11, 19), 2.0), ev(d(11, 20), 4.0)]
        result = aggregate_daily(records, "p1", BASE_DATE, 7)
        self.assertEqual(result.d.eval_count, 2)
        self.assertAlmostEqual(result.d.average, 2.5, places=9)

    def test_ag07_d_excludes_14_days_before(self) -> None:
        self.assertEqual(aggregate_daily([ev(d(11, 12), 3.0)], "p1", BASE_DATE, 7).d.eval_count, 0)


class AggregateDailyDaysAndInputTest(MixedProductsAssertions):
    def test_ag08_days_are_14_oldest_first_including_empty_days(self) -> None:
        result = aggregate_daily([ev(BASE_DATE, 4.0)], "p1", BASE_DATE, 7)
        self.assertEqual(len(result.days), 14)
        self.assertEqual(result.days[0].date, d(11, 13))
        self.assertEqual(result.days[0].eval_count, 0)
        self.assertEqual(result.days[-1].date, BASE_DATE)
        self.assertEqual(result.days[-1].eval_count, 1)

    def test_ag09_evaluations_outside_windows_are_ignored(self) -> None:
        result = aggregate_daily([ev(d(11, 12), 1.0), ev(d(11, 27), 1.0)], "p1", BASE_DATE, 7)
        self.assertEqual(
            [result.a.eval_count, result.b.eval_count, result.c.eval_count, result.d.eval_count],
            [0, 0, 0, 0],
        )
        self.assertEqual(sum(stats.eval_count for stats in result.days), 0)

    def test_ag10_window_follows_window_days(self) -> None:
        records = [ev(d(11, 21), 4.0), ev(d(11, 23), 4.0), ev(d(11, 24), 4.0)]
        result = aggregate_daily(records, "p1", BASE_DATE, 3)
        self.assertEqual((result.b.start, result.b.end, result.b.eval_count), (d(11, 24), BASE_DATE, 1))
        self.assertEqual((result.c.start, result.c.end, result.c.eval_count), (d(11, 23), d(11, 25), 2))
        self.assertEqual((result.d.start, result.d.end, result.d.eval_count), (d(11, 21), d(11, 23), 2))
        self.assertEqual(len(result.days), 6)

    def test_ag15_window_of_one_day_makes_b_equal_a_and_d_equal_c(self) -> None:
        result = aggregate_daily([ev(d(11, 25), 3.0), ev(BASE_DATE, 4.0)], "p1", BASE_DATE, 1)
        self.assertEqual(result.a.eval_count, 1)
        bw = result.b
        self.assertEqual((bw.start, bw.end, bw.eval_count, bw.average), (BASE_DATE, BASE_DATE, 1, 4.0))
        cw = result.c
        self.assertEqual((cw.start, cw.end, cw.eval_count, cw.average), (d(11, 25), d(11, 25), 1, 3.0))
        dw = result.d
        self.assertEqual((dw.start, dw.end, dw.eval_count, dw.average), (d(11, 25), d(11, 25), 1, 3.0))
        self.assertEqual([stats.date for stats in result.days], [d(11, 25), BASE_DATE])

    def test_ag11_mixed_products_are_rejected_in_ascending_order(self) -> None:
        records = [ev(BASE_DATE, 4.0, product_id="p2"), ev(BASE_DATE, 4.0, product_id="p1")]
        with self.assertRaises(CoreInputError) as cm:
            aggregate_daily(records, "p1", BASE_DATE, 7)
        self.assertMixedProducts(cm)

    def test_ag12_feedback_on_evaluation_outside_window_is_not_counted(self) -> None:
        records = [
            ev(d(11, 12), 4.0, feedbacks=[fb("f1", BASE_DATE, "thumbs_down")]),
            ev(BASE_DATE, 4.0),
        ]
        last_day = aggregate_daily(records, "p1", BASE_DATE, 7).days[-1]
        self.assertEqual(last_day.eval_count, 1)
        self.assertEqual(last_day.feedback_count, 0)
        self.assertIsNone(last_day.human_bad_rate)

    def test_ag13_no_evaluations_gives_given_product_and_zero_counts(self) -> None:
        result = aggregate_daily([], "p1", BASE_DATE, 7)
        self.assertEqual(result.product_id, "p1")
        for window in (result.b, result.c, result.d):
            self.assertEqual(window.eval_count, 0)
            self.assertIsNone(window.average)
        self.assertEqual(result.a.eval_count, 0)
        self.assertIsNone(result.a.daily_score)
        self.assertEqual(len(result.days), 14)
        self.assertEqual(sum(stats.eval_count for stats in result.days), 0)

    def test_ag14_other_product_than_given_is_rejected(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            aggregate_daily([ev(BASE_DATE, 4.0, product_id="p2")], "p1", BASE_DATE, 7)
        self.assertEqual(cm.exception.code, CoreInputErrorCode.PRODUCT_MISMATCH)
        self.assertEqual(cm.exception.expected, "p1")
        self.assertEqual(cm.exception.actual, "p2")
        self.assertEqual(str(cm.exception), "product_id が一致しません（指定: p1, データ: p2）")



# --- 5-4b. 1日分の集計を書き換えられないこと（D-65） ------------------------------


class DayStatsImmutabilityTest(unittest.TestCase):
    def test_im07_qc_mappings_cannot_be_assigned_or_deleted(self) -> None:
        stats = daily_stats([ev(BASE_DATE, 4.0)], BASE_DATE)
        for name in ("qc_score_sum", "qc_count"):
            mapping = getattr(stats, name)
            with self.subTest(name=name, op="assign"), self.assertRaises(TypeError):
                mapping["QC-01"] = 0  # type: ignore[index]
            with self.subTest(name=name, op="delete"), self.assertRaises(TypeError):
                del mapping["QC-01"]  # type: ignore[attr-defined]

    def test_im08_changing_source_dicts_does_not_affect_day_stats(self) -> None:
        qc_score_sum = {"QC-01": 4.0}
        qc_count = {"QC-01": 1}
        stats = DayStats(
            date=BASE_DATE,
            eval_count=1,
            score_sum=4.0,
            hard_gate_count=0,
            qc_score_sum=qc_score_sum,
            qc_count=qc_count,
            feedback_count=0,
            thumbs_down_count=0,
            config_versions=("v1",),
        )
        qc_score_sum["QC-01"] = 0.0
        qc_count["QC-02"] = 5
        self.assertEqual(dict(stats.qc_score_sum), {"QC-01": 4.0})
        self.assertEqual(dict(stats.qc_count), {"QC-01": 1})


if __name__ == "__main__":
    unittest.main()
