"""build_daily_report の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の 5-6（RE）。基準日 11/26・product_a。
列見出しは見せ方なので固定しない（D-24）。そのため、セルは列の名前ではなく **列の位置** で
取り出す（位置は下の *_COL で1か所に決める）。「どこかのセルに含まれるか」で確かめると、
件数 2 とデグレ件数 2、平均 0.00 とデグレか false のような取り違えを見逃すため（#14 P7）。
固定の文言（benchmark_runs の2つの列見出し: D-50、注記、「版の境目」、判定の
「発火 / 発火しない / スキップ」）だけは文言で確かめる。
表の数は判定と同じ丸めた Decimal なので、Decimal("3.50") のように比べる（D-72）。
回帰結果を使わないケースは benchmark_results=() で組み立てる（0件でも表が残ることは RE-12 で確かめる）。
回帰結果の diff・flat_diff は run_result() が diff_for_compare で取る。
"""

from __future__ import annotations

import itertools
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Mapping

from genai_quality_monitor.core.detection import detect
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

from .core_fixtures import BASE_DATE, d, day_stats, run_result

NOTE = "架空の Judge による経路確認で、値に意味はない"
DECIDING_HEADER = "平均差分（調整後・判定に使う）"
REFERENCE_HEADER = "フラットの平均差分（参考）"
DAYS = tuple(d(11, 13 + i) for i in range(14))  # 11/13〜11/26
RUN1_AT = datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc)
RUN2_AT = datetime(2026, 11, 26, 1, 0, tzinfo=timezone.utc)
D = Decimal

# 列の位置（列見出しは固定しないので、位置で取り出す: #14 P7）。負の数は後ろから数える。
CRITERION, JUDGEMENT, VALUE, THRESHOLD = 0, 1, 2, 3
TREND_DATE, TREND_SCORE, TREND_COUNT, TREND_HARD_GATE, TREND_BAD, TREND_FEEDBACK, TREND_FIRST_QC = range(7)
TREND_VERSIONS, TREND_BOUNDARY, TREND_ALERTS = -3, -2, -1
TD_DATE, TD_TRACE, TD_SCORE, TD_UNCLAMPED, TD_HARD_GATE = range(5)
TD_SHARED = -1
(
    RUN_AT, RUN_ID, RUN_KIND, RUN_VERSIONS, RUN_JUDGE, RUN_COUNT, RUN_MEAN, RUN_FLAT_MEAN, RUN_DEGRADED_COUNT,
    RUN_DEGRADED, RUN_NOTE,
) = range(11)


def alert(
    kind: AlertKind, day: date, value: float = 3.1, threshold: float = 3.2, product_id: str = "product_a"
) -> Alert:
    return Alert(kind=kind, target_date=day, value=value, threshold=threshold, product_id=product_id)


def criterion(
    kind: AlertKind, status: CriterionStatus, compared: str | None, threshold: str, value: float | None = None
) -> CriterionResult:
    """比べた値・閾値（丸めた Decimal）を文字列で書く。value は丸める前の値（書かなければ比べた値）。"""
    if value is None and compared is not None:
        value = float(compared)
    return CriterionResult(
        kind=kind, status=status, value=value, threshold=float(threshold),
        compared_threshold=D(threshold), compared_value=None if compared is None else D(compared),
    )


def criteria() -> tuple[CriterionResult, ...]:
    """① FIRED、②〜④ NOT_FIRED。"""
    return (
        criterion(AlertKind.BELOW_FLOOR, CriterionStatus.FIRED, "3.10", "3.20"),
        criterion(AlertKind.GRADUAL_DECLINE, CriterionStatus.NOT_FIRED, "-0.10", "-0.30"),
        criterion(AlertKind.SUDDEN_DROP, CriterionStatus.NOT_FIRED, "-0.20", "-0.30"),
        criterion(AlertKind.HARD_GATE_SPIKE, CriterionStatus.NOT_FIRED, "0.00", "3.00"),
    )


def aggregate(
    days: tuple[DayStats, ...] | None = None, product_id: str = "product_a", base_date: date = BASE_DATE
) -> DailyAggregate:
    if days is None:
        days = tuple(day_stats(day, 1, 4.0, config_versions=("v1",)) for day in DAYS)
    window = WindowStats(start=d(11, 20), end=BASE_DATE, eval_count=1, score_sum=4.0)
    return DailyAggregate(
        product_id=product_id, base_date=base_date, a=days[-1], b=window, c=window, d=window, days=days
    )


def detection(
    crit: tuple[CriterionResult, ...] | None = None, product_id: str = "product_a", base_date: date = BASE_DATE
) -> DetectionResult:
    crit = crit if crit is not None else criteria()
    return DetectionResult(
        product_id=product_id,
        base_date=base_date,
        criteria=crit,
        alerts=(alert(AlertKind.BELOW_FLOOR, BASE_DATE),),
    )


def td_row(
    trace_id: str,
    shared: int = 1,
    score: float = 3.9,
    unclamped: float | None = 3.9,
    *,
    target_date: date = BASE_DATE,
    product_id: str = "product_a",
) -> ThumbsDownRow:
    return ThumbsDownRow(
        target_date=target_date,
        product_id=product_id,
        trace_id=trace_id,
        message_id=f"m-{trace_id}",
        adjusted_score=score,
        adjusted_score_unclamped=unclamped,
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


def run1(base: float, new: float, **kw: Any):
    """run-1（config_change・11/26 00:00Z、v1 → v2）の結果1件。"""
    return run_result(base, new, executed_at=RUN1_AT, **kw)


def two_runs() -> tuple:
    """run-1（config_change・11/26 00:00Z）と run-2（judge_change・11/26 01:00Z）。"""
    return (
        run1(3.5, 3.3),
        run_result(
            3.5, 3.5, run_id="run-2", executed_at=RUN2_AT, kind=BenchmarkKind.JUDGE_CHANGE,
            new_version="v1", new_judge_model_id="judge-x", new_judge_prompt_version="p2",
        ),
    )


def table(report: Report, name: str) -> ReportTable:
    return next(t for t in report.tables if t.name == name)


def rows_of(inp: DailyReportInput, name: str) -> tuple[Mapping[str, Any], ...]:
    return table(build_daily_report(inp), name).rows


def cell(row: Mapping[str, Any], index: int) -> Any:
    """列の位置で取り出す（行の並びは表の columns と同じ）。"""
    return list(row.values())[index]


def assertDecimal(case: unittest.TestCase, actual: Any, expected: str | None) -> None:
    """丸めた Decimal として一致するか（3.5 と 3.50 を区別するため、文字列でも比べる）。"""
    if expected is None:
        case.assertIsNone(actual)
        return
    case.assertIsInstance(actual, Decimal)
    case.assertEqual(str(actual), expected)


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

    def test_re47_title_days_come_from_config(self) -> None:
        cfg = DetectionConfig(window_days=3, benchmark_report_days=30)
        days = tuple(day_stats(day, 1, 4.0, config_versions=("v1",)) for day in DAYS[-6:])  # 11/21〜11/26
        report = build_daily_report(
            report_input(aggregate=aggregate(days), alert_history=(), detection_config=cfg)
        )
        trend = table(report, "daily_trend")
        self.assertEqual(len(trend.rows), 6)
        self.assertIn("6日", trend.title)
        self.assertNotIn("14日", trend.title)
        self.assertIn("30日", table(report, "benchmark_runs").title)

    def test_re48_rows_cannot_be_rewritten(self) -> None:
        report = build_daily_report(report_input(benchmark_results=two_runs()))
        for t in report.tables:
            for row in t.rows:
                with self.subTest(table=t.name), self.assertRaises(TypeError):
                    row[t.columns[0]] = "書き換え"  # type: ignore[index]

    def test_rows_follow_columns(self) -> None:
        # 列の位置で取り出す前提（行のキーの並び = columns）を確かめる。
        for t in build_daily_report(report_input(benchmark_results=two_runs())).tables:
            for row in t.rows:
                with self.subTest(table=t.name):
                    self.assertEqual(tuple(row), t.columns)


class CriteriaTableTest(unittest.TestCase):
    def test_re04_four_rows_in_order_including_skipped(self) -> None:
        crit = (
            criterion(AlertKind.BELOW_FLOOR, CriterionStatus.FIRED, "3.10", "3.20"),
            criterion(AlertKind.GRADUAL_DECLINE, CriterionStatus.NOT_FIRED, "-0.10", "-0.30"),
            criterion(AlertKind.SUDDEN_DROP, CriterionStatus.SKIPPED, None, "-0.30"),
            criterion(AlertKind.HARD_GATE_SPIKE, CriterionStatus.SKIPPED, None, "3.00"),
        )
        rows = rows_of(report_input(detection=detection(crit)), "criteria")
        self.assertEqual(len(rows), 4)
        for row, kind in zip(rows, AlertKind, strict=True):
            with self.subTest(kind=kind):
                self.assertIn(kind.value, cell(row, CRITERION))

    def test_re20_each_row_has_criterion_judgement_value_and_threshold(self) -> None:
        crit = (
            criterion(AlertKind.BELOW_FLOOR, CriterionStatus.FIRED, "3.10", "3.20"),
            criterion(AlertKind.GRADUAL_DECLINE, CriterionStatus.NOT_FIRED, "-0.10", "-0.30"),
            criterion(AlertKind.SUDDEN_DROP, CriterionStatus.SKIPPED, None, "-0.30"),
            criterion(AlertKind.HARD_GATE_SPIKE, CriterionStatus.NOT_FIRED, "0.00", "3.00"),
        )
        rows = rows_of(report_input(detection=detection(crit)), "criteria")
        expected = (("発火", "3.10", "3.20"), ("発火しない", "-0.10", "-0.30"), ("スキップ", None, "-0.30"),
                    ("発火しない", "0.00", "3.00"))
        for row, (judgement, value, threshold) in zip(rows, expected, strict=True):
            with self.subTest(judgement=judgement, value=value):
                self.assertEqual(cell(row, JUDGEMENT), judgement)
                assertDecimal(self, cell(row, VALUE), value)
                assertDecimal(self, cell(row, THRESHOLD), threshold)

    def test_re29_value_is_compared_value_not_raw_value(self) -> None:
        crit = (
            criterion(AlertKind.BELOW_FLOOR, CriterionStatus.NOT_FIRED, "3.25", "3.20", value=3.249),
            criterion(AlertKind.GRADUAL_DECLINE, CriterionStatus.NOT_FIRED, "0.00", "-0.30", value=-0.004),
            criterion(AlertKind.SUDDEN_DROP, CriterionStatus.SKIPPED, None, "-0.30"),
            criterion(AlertKind.HARD_GATE_SPIKE, CriterionStatus.SKIPPED, None, "3.00"),
        )
        rows = rows_of(report_input(detection=detection(crit)), "criteria")
        assertDecimal(self, cell(rows[0], VALUE), "3.25")
        assertDecimal(self, cell(rows[1], VALUE), "0.00")
        self.assertFalse(cell(rows[1], VALUE).is_signed())

    def test_re30_rates_are_percentages_from_counts(self) -> None:
        last = day_stats(BASE_DATE, 29, 100.0, 1, feedback_count=3, thumbs_down_count=1, config_versions=("v1",))
        days = tuple(day_stats(day, 1, 4.0, config_versions=("v1",)) for day in DAYS[:-1]) + (last,)
        agg = aggregate(days)
        report = build_daily_report(report_input(aggregate=agg, detection=detect(agg, DetectionConfig())))
        hard_gate = table(report, "criteria").rows[3]
        assertDecimal(self, cell(hard_gate, VALUE), "3.45")
        assertDecimal(self, cell(hard_gate, THRESHOLD), "3.00")
        trend = table(report, "daily_trend").rows[13]
        assertDecimal(self, cell(trend, TREND_HARD_GATE), "3.45")
        assertDecimal(self, cell(trend, TREND_BAD), "33.33")


class DailyTrendTableTest(unittest.TestCase):
    def _rows(self, **overrides: Any):
        return rows_of(report_input(**overrides), "daily_trend")

    def test_re05_fourteen_rows_oldest_first(self) -> None:
        rows = self._rows()
        self.assertEqual(len(rows), 14)
        self.assertEqual(cell(rows[0], TREND_DATE), d(11, 13))
        self.assertEqual(cell(rows[13], TREND_DATE), d(11, 26))

    def test_re06_alert_history_is_shown_on_its_day(self) -> None:
        rows = self._rows()
        for i, row in enumerate(rows):
            with self.subTest(day=DAYS[i]):
                expected = {7: "sudden_drop", 13: "below_floor"}.get(i, "")  # 11/20・11/26
                self.assertEqual(cell(row, TREND_ALERTS), expected)

    def test_re07_day_without_data_remains_as_row(self) -> None:
        days = tuple(day_stats(day, 0 if day == d(11, 15) else 1, 0.0 if day == d(11, 15) else 4.0) for day in DAYS)
        row = self._rows(aggregate=aggregate(days))[2]
        self.assertEqual(cell(row, TREND_DATE), d(11, 15))
        self.assertEqual(cell(row, TREND_COUNT), 0)

    def test_re13_many_alerts_on_one_day_are_joined_in_criterion_order(self) -> None:
        history = (alert(AlertKind.SUDDEN_DROP, BASE_DATE, -0.4, -0.3), alert(AlertKind.BELOW_FLOOR, BASE_DATE))
        rows = self._rows(alert_history=history)
        self.assertEqual(cell(rows[13], TREND_ALERTS), "below_floor、sudden_drop")

    def test_re18_config_versions_are_joined(self) -> None:
        days = tuple(
            day_stats(day, 1, 4.0, config_versions=("v1", "v2") if day == d(11, 24) else ("v1",)) for day in DAYS
        )
        rows = self._rows(aggregate=aggregate(days))
        self.assertEqual(cell(rows[11], TREND_VERSIONS), "v1、v2")

    def _boundary_rows(self, versions: list[tuple[str, ...]]):
        days = tuple(
            day_stats(day, 1 if v else 0, 4.0 if v else 0.0, config_versions=v) for day, v in zip(DAYS, versions, strict=True)
        )
        return self._rows(aggregate=aggregate(days))

    def assertBoundaryOnly(self, rows, indexes: set[int]) -> None:
        for i, row in enumerate(rows):
            with self.subTest(day=DAYS[i]):
                self.assertEqual(cell(row, TREND_BOUNDARY), "版の境目" if i in indexes else "")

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
        row = self._rows(aggregate=aggregate(days))[13]
        assertDecimal(self, cell(row, TREND_SCORE), "3.50")
        self.assertEqual(cell(row, TREND_COUNT), 10)
        assertDecimal(self, cell(row, TREND_HARD_GATE), "10.00")
        assertDecimal(self, cell(row, TREND_BAD), "25.00")
        self.assertEqual(cell(row, TREND_FEEDBACK), 4)
        assertDecimal(self, cell(row, TREND_FIRST_QC), "3.00")

    def test_re22_empty_day_has_none_for_averages_and_rates(self) -> None:
        days = tuple(
            day_stats(day, 0, 0.0) if day == d(11, 15)
            else day_stats(day, 1, 4.0, qc_score_sum={"QC-01": 4.0}, qc_count={"QC-01": 1})
            for day in DAYS
        )
        row = self._rows(aggregate=aggregate(days))[2]
        self.assertEqual(cell(row, TREND_COUNT), 0)
        for index in (TREND_SCORE, TREND_HARD_GATE, TREND_BAD, TREND_FIRST_QC):
            with self.subTest(index=index):
                self.assertIsNone(cell(row, index))

    def test_re49_averages_are_decimal_means(self) -> None:
        # 6.03 / 2 は float だと 3.0149999999999997（丸めて 3.01）、10進なら 3.015（丸めて 3.02）。
        last = day_stats(BASE_DATE, 2, 6.03, qc_score_sum={"QC-01": 6.03}, qc_count={"QC-01": 2}, config_versions=("v1",))
        days = tuple(day_stats(day, 1, 4.0, config_versions=("v1",)) for day in DAYS[:-1]) + (last,)
        row = self._rows(aggregate=aggregate(days))[13]
        assertDecimal(self, cell(row, TREND_SCORE), "3.02")
        assertDecimal(self, cell(row, TREND_FIRST_QC), "3.02")


class ThumbsDownTableTest(unittest.TestCase):
    def test_re08_rows_are_same_count_and_order_as_input(self) -> None:
        rows = rows_of(report_input(), "thumbs_down")
        self.assertEqual([cell(r, TD_TRACE) for r in rows], ["td-1", "td-2"])

    def test_re17_each_row_has_shared_feedback_rows(self) -> None:
        rows = rows_of(report_input(thumbs_down_rows=(td_row("td-1", 2), td_row("td-2", 2))), "thumbs_down")
        self.assertEqual([cell(r, TD_SHARED) for r in rows], [2, 2])

    def test_re31_scores_are_rounded_to_two_places(self) -> None:
        rows = rows_of(report_input(thumbs_down_rows=(td_row("td-1", score=3.8125, unclamped=-0.1875),)), "thumbs_down")
        assertDecimal(self, cell(rows[0], TD_SCORE), "3.81")
        assertDecimal(self, cell(rows[0], TD_UNCLAMPED), "-0.19")


class BenchmarkRunsTableTest(unittest.TestCase):
    def _rows(self, results):
        return rows_of(report_input(benchmark_results=tuple(results)), "benchmark_runs")

    def test_re09_one_row_per_summary_newest_first(self) -> None:
        rows = self._rows(two_runs())
        self.assertEqual([cell(r, RUN_ID) for r in rows], ["run-2", "run-1"])

    def test_re10_judge_change_row_has_note(self) -> None:
        self.assertEqual(cell(self._rows(two_runs())[0], RUN_NOTE), NOTE)

    def test_re11_config_change_row_has_empty_note(self) -> None:
        self.assertEqual(cell(self._rows(two_runs())[1], RUN_NOTE), "")

    def test_re32_judge_change_row_has_judge_version(self) -> None:
        self.assertEqual(cell(self._rows(two_runs())[0], RUN_JUDGE), "judge-x / p2")

    def test_re33_config_change_row_has_empty_judge_version(self) -> None:
        self.assertEqual(cell(self._rows(two_runs())[1], RUN_JUDGE), "")

    def test_re12_table_remains_without_results(self) -> None:
        report = build_daily_report(report_input(benchmark_results=()))
        self.assertEqual(len(report.tables), 4)
        self.assertEqual(table(report, "benchmark_runs").rows, ())

    def test_re23_row_has_summary_values(self) -> None:
        row = self._rows([run1(3.5, 3.3, flat=(3.5, 3.5)), run1(3.5, 3.3, flat=(3.5, 3.5))])[0]
        self.assertEqual(cell(row, RUN_AT), RUN1_AT)
        self.assertEqual(cell(row, RUN_ID), "run-1")
        self.assertEqual(cell(row, RUN_KIND), "config_change")
        self.assertEqual(cell(row, RUN_VERSIONS), "v1 → v2")
        self.assertEqual(cell(row, RUN_JUDGE), "")
        self.assertEqual(cell(row, RUN_COUNT), 2)
        assertDecimal(self, cell(row, RUN_MEAN), "-0.20")
        assertDecimal(self, cell(row, RUN_FLAT_MEAN), "0.00")
        self.assertEqual(cell(row, RUN_DEGRADED_COUNT), 0)
        self.assertIs(cell(row, RUN_DEGRADED), False)
        self.assertEqual(cell(row, RUN_NOTE), "")

    def test_re24_run_with_mean_minus_0_3_is_degraded(self) -> None:
        row = self._rows([run1(3.5, 3.2), run1(3.5, 3.1), run1(3.5, 3.3)])[0]
        self.assertEqual(cell(row, RUN_COUNT), 3)
        assertDecimal(self, cell(row, RUN_MEAN), "-0.30")
        self.assertEqual(cell(row, RUN_DEGRADED_COUNT), 2)
        self.assertIs(cell(row, RUN_DEGRADED), True)

    def test_re28_fixed_headers_hold_adjusted_and_flat_means(self) -> None:
        results = [run1(3.5, 3.3, flat=(3.5, 3.5)), run1(3.5, 3.3, flat=(3.5, 3.5))]
        bench = table(build_daily_report(report_input(benchmark_results=tuple(results))), "benchmark_runs")
        columns = list(bench.columns)
        self.assertIn(DECIDING_HEADER, columns)
        self.assertIn(REFERENCE_HEADER, columns)
        self.assertLess(columns.index(DECIDING_HEADER), columns.index(REFERENCE_HEADER))
        assertDecimal(self, bench.rows[0][DECIDING_HEADER], "-0.20")
        assertDecimal(self, bench.rows[0][REFERENCE_HEADER], "0.00")

    def test_re50_shown_mean_and_degraded_never_disagree(self) -> None:
        threshold = D("-0.30")
        sr26 = [replace(run1(3.5, 3.5), diff=x, flat_diff=x) for x in (-0.2949999999999999, -0.295, -0.295)]
        row = self._rows(sr26)[0]
        assertDecimal(self, cell(row, RUN_MEAN), "-0.29")
        self.assertIs(cell(row, RUN_DEGRADED), False)
        pairs = [(3.5, 3.2), (3.5, 3.205), (3.5, 3.21), (3.5, 3.2125)]
        for size in (2, 3):
            for combo in itertools.combinations_with_replacement(pairs, size):
                row = self._rows([run1(b, n) for b, n in combo])[0]
                with self.subTest(combo=combo):
                    self.assertEqual(cell(row, RUN_MEAN) <= threshold, cell(row, RUN_DEGRADED))


class InputErrorAssertions(unittest.TestCase):
    def assertInputError(
        self, inp: DailyReportInput, code: CoreInputErrorCode, expected: object, actual: object, message: str
    ) -> None:
        with self.assertRaises(CoreInputError) as cm:
            build_daily_report(inp)
        error = cm.exception
        self.assertEqual(error.code, code)
        self.assertEqual(error.expected, expected)
        self.assertEqual(error.actual, actual)
        self.assertEqual(str(error), message)

    def assertProductMismatch(self, inp: DailyReportInput, source: str, actual: str) -> None:
        self.assertInputError(
            inp, CoreInputErrorCode.PRODUCT_MISMATCH, "product_a", actual,
            f"product_id が一致しません（レポート: product_a, {source}: {actual}）",
        )


class ProductMismatchTest(InputErrorAssertions):
    def _inp(self, aggregate_product: str, detection_product: str) -> DailyReportInput:
        return report_input(
            aggregate=aggregate(product_id=aggregate_product), detection=detection(product_id=detection_product)
        )

    def test_re14_aggregate_product_mismatch(self) -> None:
        self.assertProductMismatch(self._inp("product_b", "product_a"), "集計", "product_b")

    def test_re15_detection_product_mismatch_names_detection(self) -> None:
        self.assertProductMismatch(self._inp("product_a", "product_c"), "検知結果", "product_c")

    def test_re16_aggregate_is_checked_first(self) -> None:
        self.assertProductMismatch(self._inp("product_b", "product_c"), "集計", "product_b")

    def test_re34_alert_history_product_mismatch(self) -> None:
        history = (alert(AlertKind.SUDDEN_DROP, d(11, 20)), alert(AlertKind.BELOW_FLOOR, BASE_DATE, product_id="product_b"))
        self.assertProductMismatch(report_input(alert_history=history), "アラート履歴", "product_b")

    def test_re35_thumbs_down_product_mismatch(self) -> None:
        rows = (td_row("td-1"), td_row("td-2", product_id="product_b"))
        self.assertProductMismatch(report_input(thumbs_down_rows=rows), "thumbs_down", "product_b")

    def test_re36_benchmark_result_product_mismatch(self) -> None:
        inp = report_input(benchmark_results=(run1(3.5, 3.3, product_id="product_b"),))
        self.assertProductMismatch(inp, "回帰結果", "product_b")

    def test_re39_product_is_checked_before_date(self) -> None:
        history = (alert(AlertKind.BELOW_FLOOR, BASE_DATE, product_id="product_b"),)
        inp = report_input(aggregate=aggregate(base_date=d(11, 25)), alert_history=history)
        self.assertProductMismatch(inp, "アラート履歴", "product_b")


class BaseDateMismatchTest(InputErrorAssertions):
    def test_re37_aggregate_base_date_mismatch(self) -> None:
        self.assertInputError(
            report_input(aggregate=aggregate(base_date=d(11, 25))),
            CoreInputErrorCode.BASE_DATE_MISMATCH, BASE_DATE, d(11, 25),
            "基準日が一致しません（レポート: 2026-11-26, 集計: 2026-11-25）",
        )

    def test_re38_detection_base_date_mismatch(self) -> None:
        self.assertInputError(
            report_input(detection=detection(base_date=d(11, 27))),
            CoreInputErrorCode.BASE_DATE_MISMATCH, BASE_DATE, d(11, 27),
            "基準日が一致しません（レポート: 2026-11-26, 検知結果: 2026-11-27）",
        )


TREND_WINDOW = (d(11, 13), BASE_DATE)
RUN_WINDOW = (d(8, 29), BASE_DATE)  # 基準日 − 89日 〜 基準日


class OutOfWindowTest(InputErrorAssertions):
    def assertOutOfWindow(self, inp: DailyReportInput, source: str, window: tuple[date, date], actual: date) -> None:
        self.assertInputError(
            inp, CoreInputErrorCode.OUT_OF_WINDOW, window, actual,
            f"{source}の日付が期間の外です（期間: {window[0].isoformat()}〜{window[1].isoformat()}, "
            f"日付: {actual.isoformat()}）",
        )

    def test_re40_first_day_of_trend_window_is_accepted(self) -> None:
        inp = report_input(
            alert_history=(alert(AlertKind.BELOW_FLOOR, d(11, 13)),),
            thumbs_down_rows=(td_row("td-1", target_date=d(11, 13)),),
        )
        rows = rows_of(inp, "daily_trend")
        self.assertEqual(cell(rows[0], TREND_ALERTS), "below_floor")

    def test_re41_alert_before_trend_window(self) -> None:
        inp = report_input(alert_history=(alert(AlertKind.BELOW_FLOOR, d(11, 12)),))
        self.assertOutOfWindow(inp, "アラート履歴", TREND_WINDOW, d(11, 12))

    def test_re42_thumbs_down_after_trend_window(self) -> None:
        inp = report_input(thumbs_down_rows=(td_row("td-1", target_date=d(11, 27)),))
        self.assertOutOfWindow(inp, "thumbs_down", TREND_WINDOW, d(11, 27))

    def test_re43_first_jst_day_of_run_window_is_accepted(self) -> None:
        at = datetime(2026, 8, 28, 15, 0, tzinfo=timezone.utc)  # JST 08/29 00:00
        rows = rows_of(report_input(benchmark_results=(run_result(3.5, 3.3, executed_at=at),)), "benchmark_runs")
        self.assertEqual(len(rows), 1)

    def test_re44_run_before_window_uses_jst_date(self) -> None:
        at = datetime(2026, 8, 28, 14, 59, 59, tzinfo=timezone.utc)  # JST 08/28 23:59:59
        inp = report_input(benchmark_results=(run_result(3.5, 3.3, executed_at=at),))
        self.assertOutOfWindow(inp, "回帰結果", RUN_WINDOW, d(8, 28))

    def test_re45_run_after_base_date_in_jst(self) -> None:
        at = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)  # JST 11/27 00:00
        inp = report_input(benchmark_results=(run_result(3.5, 3.3, executed_at=at),))
        self.assertOutOfWindow(inp, "回帰結果", RUN_WINDOW, d(11, 27))

    def test_re46_alert_history_is_checked_first(self) -> None:
        inp = report_input(
            thumbs_down_rows=(td_row("td-1", target_date=d(11, 27)),),
            alert_history=(alert(AlertKind.BELOW_FLOOR, d(11, 12)),),
        )
        self.assertOutOfWindow(inp, "アラート履歴", TREND_WINDOW, d(11, 12))


if __name__ == "__main__":
    unittest.main()
