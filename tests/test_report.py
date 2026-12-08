"""build_daily_report の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の 5-6（RE）。基準日 11/26・product_a。
列見出しは見せ方なので固定しない（D-24）。そのため、セルは列の名前ではなく「その行の値に
含まれるか」で確かめる。固定の文言（benchmark_runs の2つの列見出し: D-50、注記、「版の境目」、
判定の「発火 / 発火しない / スキップ」）だけは文言で確かめる。
回帰結果を使わないケースは benchmark_results=() で組み立てる（0件でも表が残ることは RE-12 で確かめる）。
回帰結果の diff・flat_diff は run_result() が diff_for_compare で取る。
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping

from genai_quality_monitor.core.errors import CoreInputError, CoreInputErrorCode
from genai_quality_monitor.core.models import (
    Alert,
    AlertKind,
    BenchmarkKind,
    CriterionResult,
    CriterionStatus,
    DailyAggregate,
    DailyReportInput,
    DayStats,
    DetectionConfig,
    DetectionResult,
    Report,
    ReportTable,
    ThumbsDownRow,
    WindowStats,
)
from genai_quality_monitor.core.report import build_daily_report

from .core_fixtures import BASE_DATE, EXEC_0000, EXEC_0100, d, day_stats, run_result

NOTE = "架空の Judge による経路確認で、値に意味はない"
DECIDING_HEADER = "平均差分（調整後・判定に使う）"
REFERENCE_HEADER = "フラットの平均差分（参考）"
DAYS = tuple(d(11, 13 + i) for i in range(14))  # 11/13〜11/26


def alert(kind: AlertKind, day: date, value: float = 3.1, threshold: float = 3.2) -> Alert:
    return Alert(kind=kind, target_date=day, value=value, threshold=threshold, product_id="product_a")


def criteria(
    statuses=(CriterionStatus.FIRED, CriterionStatus.NOT_FIRED, CriterionStatus.NOT_FIRED, CriterionStatus.NOT_FIRED),
    values=(3.1, -0.1, -0.2, 0.0),
) -> tuple[CriterionResult, ...]:
    kinds = (AlertKind.BELOW_FLOOR, AlertKind.GRADUAL_DECLINE, AlertKind.SUDDEN_DROP, AlertKind.HARD_GATE_SPIKE)
    thresholds = (3.2, -0.3, -0.3, 0.03)
    return tuple(
        CriterionResult(kind=k, status=s, value=v, threshold=t, compared_threshold=Decimal(str(t)))
        for k, s, v, t in zip(kinds, statuses, values, thresholds, strict=True)
    )


def aggregate(days: tuple[DayStats, ...] | None = None, product_id: str = "product_a") -> DailyAggregate:
    if days is None:
        days = tuple(day_stats(day, 1, 4.0, config_versions=("v1",)) for day in DAYS)
    window = WindowStats(start=d(11, 20), end=BASE_DATE, eval_count=1, score_sum=4.0)
    return DailyAggregate(
        product_id=product_id, base_date=BASE_DATE, a=days[-1], b=window, c=window, d=window, days=days
    )


def detection(crit: tuple[CriterionResult, ...] | None = None, product_id: str = "product_a") -> DetectionResult:
    crit = crit if crit is not None else criteria()
    return DetectionResult(
        product_id=product_id,
        base_date=BASE_DATE,
        criteria=crit,
        alerts=(alert(AlertKind.BELOW_FLOOR, BASE_DATE),),
    )


def td_row(trace_id: str, shared: int = 1) -> ThumbsDownRow:
    return ThumbsDownRow(
        target_date=BASE_DATE,
        trace_id=trace_id,
        message_id=f"m-{trace_id}",
        adjusted_score=3.9,
        adjusted_score_unclamped=3.9,
        hard_gate_triggered=False,
        qc_scores={},
        qc_reasons={},
        comments=("答えがずれている",),
        shared_feedback_rows=shared,
    )


def report_input(**overrides: Any) -> DailyReportInput:
    """上の入力（基準日 11/26・product_a、① が発火、アラート履歴 11/20 に ③・11/26 に ①、thumbs_down 2行）。"""
    base = DailyReportInput(
        product_id="product_a",
        base_date=BASE_DATE,
        aggregate=aggregate(),
        detection=detection(),
        alert_history=(alert(AlertKind.SUDDEN_DROP, d(11, 20), -0.4, -0.3), alert(AlertKind.BELOW_FLOOR, BASE_DATE)),
        benchmark_results=(),
        thumbs_down_rows=(td_row("td-1"), td_row("td-2")),
        detection_config=DetectionConfig(),
    )
    return replace(base, **overrides)


def two_runs() -> tuple:
    """run-1（config_change・11/27 00:00Z）と run-2（judge_change・11/27 01:00Z）。"""
    return (
        run_result(3.5, 3.3),
        run_result(
            3.5, 3.5, run_id="run-2", executed_at=EXEC_0100, kind=BenchmarkKind.JUDGE_CHANGE,
            new_version="v1", new_judge_model_id="judge-x", new_judge_prompt_version="p2",
        ),
    )


def table(report: Report, name: str) -> ReportTable:
    return next(t for t in report.tables if t.name == name)


def values(row: Mapping[str, Any]) -> list[Any]:
    return list(row.values())


def has_text(row: Mapping[str, Any], text: str) -> bool:
    return any(isinstance(v, str) and text in v for v in row.values())


def has_date(row: Mapping[str, Any], day: date) -> bool:
    return any(v == day or v == day.isoformat() for v in row.values())


def has_datetime(row: Mapping[str, Any], at: datetime) -> bool:
    texts = {at.isoformat(), at.isoformat().replace("+00:00", "Z")}
    return any(v == at or v in texts for v in row.values())


def has_identical(row: Mapping[str, Any], value: object) -> bool:
    """True / False を 1 / 0 と取り違えないよう、同一のオブジェクトかで見る。"""
    return any(v is value for v in row.values())


def has_alert_kind(row: Mapping[str, Any]) -> bool:
    return any(has_text(row, kind.value) for kind in AlertKind)


class ReportShapeTest(unittest.TestCase):
    def test_re01_report_has_product_and_base_date(self) -> None:
        report = build_daily_report(report_input())
        self.assertEqual(report.product_id, "product_a")
        self.assertEqual(report.target_date, BASE_DATE)

    def test_re02_four_tables_in_order(self) -> None:
        report = build_daily_report(report_input())
        self.assertEqual(
            tuple(t.name for t in report.tables), ("criteria", "daily_trend", "thumbs_down", "benchmark_runs")
        )

    def test_re03_report_alerts_are_detection_alerts(self) -> None:
        inp = report_input()
        self.assertEqual(build_daily_report(inp).alerts, inp.detection.alerts)


class CriteriaTableTest(unittest.TestCase):
    def test_re04_four_rows_in_order_including_skipped(self) -> None:
        crit = criteria(
            statuses=(CriterionStatus.FIRED, CriterionStatus.NOT_FIRED, CriterionStatus.SKIPPED, CriterionStatus.SKIPPED),
            values=(3.1, -0.1, None, None),
        )
        rows = table(build_daily_report(report_input(detection=detection(crit))), "criteria").rows
        self.assertEqual(len(rows), 4)
        self.assertIn(3.1, values(rows[0]))
        self.assertIn(-0.1, values(rows[1]))
        self.assertIn(3.2, values(rows[0]))
        self.assertIn(0.03, values(rows[3]))

    def test_re20_each_row_has_criterion_judgement_value_and_threshold(self) -> None:
        crit = criteria(
            statuses=(CriterionStatus.FIRED, CriterionStatus.NOT_FIRED, CriterionStatus.SKIPPED, CriterionStatus.NOT_FIRED),
            values=(3.1, -0.1, None, 0.0),
        )
        rows = table(build_daily_report(report_input(detection=detection(crit))), "criteria").rows
        expected = (("発火", 3.1, 3.2), ("発火しない", -0.1, -0.3), ("スキップ", None, -0.3), ("発火しない", 0.0, 0.03))
        self.assertEqual(len(rows), 4)
        for row, (judgement, value, threshold) in zip(rows, expected, strict=True):
            with self.subTest(judgement=judgement, value=value):
                cells = values(row)
                self.assertIn(judgement, cells)
                self.assertIn(value, cells)
                self.assertIn(threshold, cells)


class DailyTrendTableTest(unittest.TestCase):
    def _rows(self, **overrides: Any):
        return table(build_daily_report(report_input(**overrides)), "daily_trend").rows

    def test_re05_fourteen_rows_oldest_first(self) -> None:
        rows = self._rows()
        self.assertEqual(len(rows), 14)
        self.assertTrue(has_date(rows[0], d(11, 13)))
        self.assertTrue(has_date(rows[13], d(11, 26)))

    def test_re06_alert_history_is_shown_on_its_day(self) -> None:
        rows = self._rows()
        self.assertTrue(has_text(rows[7], "sudden_drop"))  # 11/20
        self.assertTrue(has_text(rows[13], "below_floor"))  # 11/26
        for i in set(range(14)) - {7, 13}:
            with self.subTest(day=DAYS[i]):
                self.assertFalse(has_alert_kind(rows[i]))

    def test_re07_day_without_data_remains_as_row(self) -> None:
        days = tuple(day_stats(day, 0 if day == d(11, 15) else 1, 0.0 if day == d(11, 15) else 4.0) for day in DAYS)
        rows = self._rows(aggregate=aggregate(days))
        self.assertTrue(has_date(rows[2], d(11, 15)))
        self.assertIn(0, values(rows[2]))

    def test_re13_many_alerts_on_one_day_are_joined_in_criterion_order(self) -> None:
        history = (alert(AlertKind.SUDDEN_DROP, BASE_DATE, -0.4, -0.3), alert(AlertKind.BELOW_FLOOR, BASE_DATE))
        rows = self._rows(alert_history=history)
        self.assertIn("below_floor、sudden_drop", values(rows[13]))

    def test_re18_config_versions_are_joined(self) -> None:
        days = tuple(
            day_stats(day, 1, 4.0, config_versions=("v1", "v2") if day == d(11, 24) else ("v1",)) for day in DAYS
        )
        rows = self._rows(aggregate=aggregate(days))
        self.assertIn("v1、v2", values(rows[11]))

    def _boundary_rows(self, versions: list[tuple[str, ...]]):
        days = tuple(
            day_stats(day, 1 if v else 0, 4.0 if v else 0.0, config_versions=v) for day, v in zip(DAYS, versions, strict=True)
        )
        return self._rows(aggregate=aggregate(days))

    def assertBoundaryOnly(self, rows, indexes: set[int]) -> None:
        for i, row in enumerate(rows):
            with self.subTest(day=DAYS[i]):
                self.assertEqual(has_text(row, "版の境目"), i in indexes)

    def test_re19_boundary_is_written_where_version_changes(self) -> None:
        rows = self._boundary_rows([("v1",)] * 11 + [("v2",)] * 3)
        self.assertBoundaryOnly(rows, {11})  # 11/24

    def test_re25_boundary_after_empty_day_compares_with_last_day_with_data(self) -> None:
        rows = self._boundary_rows([("v1",)] * 8 + [()] + [("v2",)] * 5)
        self.assertBoundaryOnly(rows, {9})  # 11/22

    def test_re26_same_version_across_empty_day_is_not_boundary(self) -> None:
        rows = self._boundary_rows([("v1",)] * 8 + [()] + [("v1",)] * 5)
        self.assertBoundaryOnly(rows, set())

    def test_re27_first_day_after_leading_empty_days_is_not_boundary(self) -> None:
        rows = self._boundary_rows([()] * 3 + [("v2",)] * 11)
        self.assertBoundaryOnly(rows, set())

    def test_re21_row_has_daily_values(self) -> None:
        last = day_stats(
            BASE_DATE, 10, 35.0, 1, feedback_count=4, thumbs_down_count=1,
            qc_score_sum={"QC-01": 30.0}, qc_count={"QC-01": 10}, config_versions=("v1",),
        )
        days = tuple(day_stats(day, 1, 4.0, config_versions=("v1",)) for day in DAYS[:-1]) + (last,)
        cells = values(self._rows(aggregate=aggregate(days))[13])
        for expected in (3.5, 10, 0.1, 0.25, 4, 3.0):
            with self.subTest(expected=expected):
                self.assertIn(expected, cells)

    def test_re22_empty_day_has_none_for_averages_and_rates(self) -> None:
        days = tuple(day_stats(day, 0 if day == d(11, 15) else 1, 0.0 if day == d(11, 15) else 4.0) for day in DAYS)
        cells = values(self._rows(aggregate=aggregate(days))[2])
        self.assertIn(0, cells)
        self.assertGreaterEqual(sum(1 for v in cells if v is None), 3)
        self.assertFalse(any(type(v) is float and v == 0.0 for v in cells))


class ThumbsDownTableTest(unittest.TestCase):
    def test_re08_rows_are_same_count_and_order_as_input(self) -> None:
        rows = table(build_daily_report(report_input()), "thumbs_down").rows
        self.assertEqual(len(rows), 2)
        self.assertIn("td-1", values(rows[0]))
        self.assertIn("td-2", values(rows[1]))

    def test_re17_each_row_has_shared_feedback_rows(self) -> None:
        inp = report_input(thumbs_down_rows=(td_row("td-1", 2), td_row("td-2", 2)))
        rows = table(build_daily_report(inp), "thumbs_down").rows
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn(2, values(row))


class BenchmarkRunsTableTest(unittest.TestCase):
    def _rows(self, results):
        return table(build_daily_report(report_input(benchmark_results=tuple(results))), "benchmark_runs").rows

    def test_re09_one_row_per_summary_newest_first(self) -> None:
        rows = self._rows(two_runs())
        self.assertEqual(len(rows), 2)
        self.assertIn("run-2", values(rows[0]))
        self.assertIn("run-1", values(rows[1]))

    def test_re10_judge_change_row_has_note(self) -> None:
        rows = self._rows(two_runs())
        self.assertIn(NOTE, values(rows[0]))

    def test_re11_config_change_row_has_empty_note(self) -> None:
        rows = self._rows(two_runs())
        self.assertNotIn(NOTE, values(rows[1]))
        self.assertTrue(any(v == "" or v is None for v in values(rows[1])))

    def test_re12_table_remains_without_results(self) -> None:
        report = build_daily_report(report_input(benchmark_results=()))
        self.assertEqual(len(report.tables), 4)
        self.assertEqual(table(report, "benchmark_runs").rows, ())

    def test_re23_row_has_summary_values(self) -> None:
        results = [run_result(3.5, 3.3, flat=(3.5, 3.5)), run_result(3.5, 3.3, flat=(3.5, 3.5))]
        row = self._rows(results)[0]
        cells = values(row)
        self.assertTrue(has_datetime(row, EXEC_0000))
        self.assertIn("run-1", cells)
        self.assertTrue(has_text(row, "config_change"))
        self.assertTrue(has_text(row, "v1") and has_text(row, "v2"))
        self.assertIn(2, cells)
        self.assertIn(Decimal("-0.2"), cells)
        self.assertIn(0.0, cells)
        self.assertTrue(has_identical(row, False))
        self.assertNotIn(NOTE, cells)

    def test_re24_run_with_mean_minus_0_3_is_degraded(self) -> None:
        row = self._rows([run_result(3.5, 3.2), run_result(3.5, 3.2)])[0]
        cells = values(row)
        self.assertIn(Decimal("-0.3"), cells)
        self.assertIn(2, cells)
        self.assertTrue(has_identical(row, True))

    def test_re28_fixed_headers_hold_adjusted_and_flat_means(self) -> None:
        results = [run_result(3.5, 3.3, flat=(3.5, 3.5)), run_result(3.5, 3.3, flat=(3.5, 3.5))]
        report = build_daily_report(report_input(benchmark_results=tuple(results)))
        bench = table(report, "benchmark_runs")
        columns = list(bench.columns)
        self.assertIn(DECIDING_HEADER, columns)
        self.assertIn(REFERENCE_HEADER, columns)
        self.assertLess(columns.index(DECIDING_HEADER), columns.index(REFERENCE_HEADER))
        self.assertEqual(bench.rows[0][DECIDING_HEADER], Decimal("-0.2"))
        self.assertEqual(bench.rows[0][REFERENCE_HEADER], Decimal("0"))


class ProductMismatchTest(unittest.TestCase):
    def _mismatch(self, aggregate_product: str, detection_product: str, actual: str) -> None:
        inp = report_input(
            aggregate=aggregate(product_id=aggregate_product), detection=detection(product_id=detection_product)
        )
        with self.assertRaises(CoreInputError) as cm:
            build_daily_report(inp)
        error = cm.exception
        self.assertEqual(error.code, CoreInputErrorCode.PRODUCT_MISMATCH)
        self.assertEqual(error.expected, "product_a")
        self.assertEqual(error.actual, actual)
        self.assertEqual(str(error), f"product_id が一致しません（レポート: product_a, 集計: {actual}）")

    def test_re14_aggregate_product_mismatch(self) -> None:
        self._mismatch("product_b", "product_a", "product_b")

    def test_re15_detection_product_mismatch_uses_same_message(self) -> None:
        self._mismatch("product_a", "product_c", "product_c")

    def test_re16_aggregate_is_checked_first(self) -> None:
        self._mismatch("product_b", "product_c", "product_b")


if __name__ == "__main__":
    unittest.main()
