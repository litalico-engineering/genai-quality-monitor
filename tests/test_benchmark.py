"""compare_with_baseline・is_degraded・summarize_runs の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の 5-2（CB）・5-3（DG）・5-4（SR）。
回帰結果 R(...) は tests/core_fixtures.py の run_result()（diff は RUN_DIFFS の値で、diff_for_compare を通さない）。
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

from genai_quality_monitor.core.benchmark import compare_with_baseline, is_degraded, summarize_runs
from genai_quality_monitor.core.errors import CoreInputError, CoreInputErrorCode
from genai_quality_monitor.core.models import (
    BenchmarkKind,
    BenchmarkPoolEntry,
    RunContext,
    ScoredJudgement,
    ScoreResult,
)

from .core_fixtures import EXEC_0000, EXEC_0100, d, run_result

CONFIG_CHANGE = BenchmarkKind.CONFIG_CHANGE
JUDGE_CHANGE = BenchmarkKind.JUDGE_CHANGE
THRESHOLD = -0.3

CTX_CONFIG = RunContext(
    run_id="run-1",
    kind=CONFIG_CHANGE,
    executed_at_utc=EXEC_0000,
    new_judge_model_id=None,
    new_judge_prompt_version=None,
)
CTX_JUDGE = RunContext(
    run_id="run-2",
    kind=JUDGE_CHANGE,
    executed_at_utc=EXEC_0100,
    new_judge_model_id="judge-x",
    new_judge_prompt_version="p2",
)


def entry(
    *,
    adjusted: float = 3.5,
    flat: float = 3.6,
    config_version: str = "v1",
    trace_id: str = "t-001",
    product_id: str = "product_a",
) -> BenchmarkPoolEntry:
    return BenchmarkPoolEntry(
        trace_id=trace_id,
        product_id=product_id,
        target_date_jst=d(11, 26),
        stored_at_utc=datetime(2026, 11, 26, 3, tzinfo=timezone.utc),
        base_adjusted_score=adjusted,
        base_flat_score=flat,
        base_qc_scores={},
        config_version=config_version,
    )


def scored(
    *,
    adjusted: float = 3.0,
    flat: float = 3.4,
    config_version: str = "v2",
    trace_id: str = "t-001",
    product_id: str = "product_a",
) -> ScoredJudgement:
    return ScoredJudgement(
        trace_id=trace_id,
        product_id=product_id,
        config_version=config_version,
        result=ScoreResult(adjusted, flat, False, adjusted, flat),
        qc_scores={},
        qc_eligible={},
    )


class CoreInputErrorAssertions(unittest.TestCase):
    def assertCoreInputError(
        self, cm, code: CoreInputErrorCode, expected: object, actual: object, message: str | None
    ) -> None:
        error = cm.exception
        self.assertIsInstance(error, ValueError)
        self.assertEqual(error.code, code)
        self.assertEqual(error.expected, expected)
        self.assertEqual(error.actual, actual)
        if message is not None:
            self.assertEqual(str(error), message)


# --- 5-2. compare_with_baseline -----------------------------------------------


class CompareWithBaselineTest(CoreInputErrorAssertions):
    def test_cb01_base_and_new_are_paired_and_diff_is_new_minus_base(self) -> None:
        result = compare_with_baseline(entry(), scored(), CTX_CONFIG)
        self.assertEqual(result.base_adjusted_score, 3.5)
        self.assertEqual(result.new_adjusted_score, 3.0)
        self.assertEqual(result.diff, -0.5)

    def test_cb02_versions_come_from_entry_and_scored(self) -> None:
        result = compare_with_baseline(entry(), scored(), CTX_CONFIG)
        self.assertEqual(result.base_config_version, "v1")
        self.assertEqual(result.new_config_version, "v2")

    def test_cb03_run_information_comes_from_ctx(self) -> None:
        result = compare_with_baseline(entry(), scored(), CTX_CONFIG)
        self.assertEqual(result.run_id, "run-1")
        self.assertEqual(result.kind, CONFIG_CHANGE)
        self.assertEqual(result.executed_at_utc, EXEC_0000)
        self.assertEqual(result.trace_id, "t-001")

    def test_cb04_config_change_has_no_judge_versions(self) -> None:
        result = compare_with_baseline(entry(), scored(), CTX_CONFIG)
        self.assertIsNone(result.new_judge_model_id)
        self.assertIsNone(result.new_judge_prompt_version)

    def test_cb05_judge_change_takes_judge_versions_from_ctx(self) -> None:
        result = compare_with_baseline(entry(), scored(config_version="v1"), CTX_JUDGE)
        self.assertEqual(result.kind, JUDGE_CHANGE)
        self.assertEqual(result.new_judge_model_id, "judge-x")
        self.assertEqual(result.new_judge_prompt_version, "p2")
        self.assertEqual(result.base_config_version, "v1")

    def test_cb06_trace_id_mismatch_is_rejected(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(trace_id="t-999"), CTX_CONFIG)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.TRACE_ID_MISMATCH, "t-001", "t-999",
            "trace_id が一致しません（テストセット: t-001, 新スコア: t-999）",
        )

    def test_cb07_config_change_with_judge_versions_is_rejected(self) -> None:
        ctx = replace(CTX_CONFIG, new_judge_model_id="judge-x", new_judge_prompt_version="p2")
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(), ctx)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.KIND_CONTEXT_MISMATCH, None, ("judge-x", "p2"),
            "config_change では Judge の版を指定できません（モデル: judge-x, プロンプト: p2）",
        )

    def test_cb08_one_judge_version_is_also_rejected_and_missing_side_is_nashi(self) -> None:
        ctx = replace(CTX_CONFIG, new_judge_model_id="judge-x")
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(), ctx)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.KIND_CONTEXT_MISMATCH, None, ("judge-x", None),
            "config_change では Judge の版を指定できません（モデル: judge-x, プロンプト: なし）",
        )

    def test_cb18_judge_change_without_judge_versions_is_rejected(self) -> None:
        ctx = replace(CTX_JUDGE, new_judge_model_id=None, new_judge_prompt_version=None)
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(config_version="v1"), ctx)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.KIND_CONTEXT_MISMATCH, None, (None, None),
            "judge_change では Judge の版が必要です（モデル: なし, プロンプト: なし）",
        )

    def test_cb19_judge_change_with_one_judge_version_is_rejected(self) -> None:
        ctx = replace(CTX_JUDGE, new_judge_prompt_version=None)
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(config_version="v1"), ctx)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.KIND_CONTEXT_MISMATCH, None, ("judge-x", None),
            "judge_change では Judge の版が必要です（モデル: judge-x, プロンプト: なし）",
        )

    def test_cb09_diff_uses_decimal_and_is_degraded(self) -> None:
        result = compare_with_baseline(entry(adjusted=3.5), scored(adjusted=3.205), CTX_CONFIG)
        self.assertEqual(result.diff, -0.295)
        self.assertIs(is_degraded(result.diff, THRESHOLD), True)

    def test_cb10_same_decimal_diff_for_another_pair(self) -> None:
        result = compare_with_baseline(entry(adjusted=3.305), scored(adjusted=3.01), CTX_CONFIG)
        self.assertEqual(result.diff, -0.295)

    def test_cb11_flat_diff_is_recorded_with_decimal(self) -> None:
        result = compare_with_baseline(entry(flat=3.6), scored(flat=3.4), CTX_CONFIG)
        self.assertEqual(result.flat_diff, -0.2)

    def test_cb12_different_versions_are_not_rejected(self) -> None:
        result = compare_with_baseline(entry(config_version="v0"), scored(config_version="v1"), CTX_JUDGE)
        self.assertEqual(result.base_config_version, "v0")
        self.assertEqual(result.new_config_version, "v1")

    def test_cb13_flat_scores_are_kept_as_base_and_new(self) -> None:
        result = compare_with_baseline(entry(flat=3.6), scored(flat=3.4), CTX_CONFIG)
        self.assertEqual(result.base_flat_score, 3.6)
        self.assertEqual(result.new_flat_score, 3.4)

    def test_cb14_product_id_comes_from_entry(self) -> None:
        self.assertEqual(compare_with_baseline(entry(), scored(), CTX_CONFIG).product_id, "product_a")

    def test_cb15_product_id_mismatch_is_rejected(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(product_id="product_b"), CTX_CONFIG)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.PRODUCT_MISMATCH, "product_a", "product_b",
            "product_id が一致しません（テストセット: product_a, 新スコア: product_b）",
        )

    def test_cb16_trace_id_is_checked_before_product_id(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(trace_id="t-999", product_id="product_b"), CTX_CONFIG)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.TRACE_ID_MISMATCH, "t-001", "t-999",
            "trace_id が一致しません（テストセット: t-001, 新スコア: t-999）",
        )

    def test_cb17_product_id_is_checked_before_judge_versions(self) -> None:
        ctx = replace(CTX_CONFIG, new_judge_model_id="judge-x", new_judge_prompt_version="p2")
        with self.assertRaises(CoreInputError) as cm:
            compare_with_baseline(entry(), scored(product_id="product_b"), ctx)
        self.assertCoreInputError(
            cm, CoreInputErrorCode.PRODUCT_MISMATCH, "product_a", "product_b",
            "product_id が一致しません（テストセット: product_a, 新スコア: product_b）",
        )


# --- 5-3. is_degraded ---------------------------------------------------------


class IsDegradedTest(unittest.TestCase):
    def test_dg01_exactly_minus_0_3_is_degraded(self) -> None:
        self.assertIs(is_degraded(-0.3, THRESHOLD), True)

    def test_dg02_minus_0_29_is_not_degraded(self) -> None:
        self.assertIs(is_degraded(-0.29, THRESHOLD), False)

    def test_dg03_float_error_above_minus_0_3_is_rounded_and_degraded(self) -> None:
        self.assertIs(is_degraded(-0.2999999999999998, THRESHOLD), True)

    def test_dg04_minus_0_295_rounds_to_minus_0_30_and_is_degraded(self) -> None:
        self.assertIs(is_degraded(-0.295, THRESHOLD), True)

    def test_dg05_minus_0_294_rounds_to_minus_0_29_and_is_not_degraded(self) -> None:
        self.assertIs(is_degraded(-0.294, THRESHOLD), False)

    def test_dg06_positive_diff_is_not_degraded(self) -> None:
        self.assertIs(is_degraded(0.5, THRESHOLD), False)

    def test_dg07_large_drop_is_degraded(self) -> None:
        self.assertIs(is_degraded(-1.0, THRESHOLD), True)

    def test_dg08_minus_0_2875_rounds_to_minus_0_29_and_is_not_degraded(self) -> None:
        self.assertIs(is_degraded(-0.2875, THRESHOLD), False)


# --- 5-4. summarize_runs ------------------------------------------------------


class SummarizeRunsGroupingTest(unittest.TestCase):
    def test_sr01_no_results_give_empty_tuple(self) -> None:
        self.assertEqual(summarize_runs((), THRESHOLD), ())

    def test_sr02_same_run_and_product_make_one_summary(self) -> None:
        summaries = summarize_runs([run_result(3.5, 3.5) for _ in range(3)], THRESHOLD)
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0].product_id, "product_a")
        self.assertEqual(summaries[0].count, 3)

    def test_sr03_different_run_ids_make_separate_summaries(self) -> None:
        results = [
            run_result(3.5, 3.5, run_id="run-1"),
            run_result(3.5, 3.5, run_id="run-1"),
            run_result(3.5, 3.5, run_id="run-2"),
        ]
        counts = {s.run_id: s.count for s in summarize_runs(results, THRESHOLD)}
        self.assertEqual(counts, {"run-1": 2, "run-2": 1})

    def test_sr12_kind_and_new_version_are_taken_from_results(self) -> None:
        result = run_result(
            3.5, 3.5, run_id="run-2", executed_at=EXEC_0100, kind=JUDGE_CHANGE, new_version="v1",
            new_judge_model_id="judge-x", new_judge_prompt_version="p2",
        )
        summary = summarize_runs([result], THRESHOLD)[0]
        self.assertEqual(summary.kind, JUDGE_CHANGE)
        self.assertEqual(summary.new_config_version, "v1")

    def test_sr29_judge_versions_are_taken_from_results(self) -> None:
        judge = run_result(
            3.5, 3.5, run_id="run-2", executed_at=EXEC_0100, kind=JUDGE_CHANGE, new_version="v1",
            new_judge_model_id="judge-x", new_judge_prompt_version="p2",
        )
        by_run = {s.run_id: s for s in summarize_runs([judge, run_result(3.5, 3.5)], THRESHOLD)}
        self.assertEqual(
            (by_run["run-2"].new_judge_model_id, by_run["run-2"].new_judge_prompt_version), ("judge-x", "p2")
        )
        self.assertEqual((by_run["run-1"].new_judge_model_id, by_run["run-1"].new_judge_prompt_version), (None, None))

    def test_sr19_different_products_in_same_run_are_judged_separately(self) -> None:
        results = [run_result(3.5, 3.0, product_id="product_a") for _ in range(2)] + [
            run_result(3.5, 3.5, product_id="product_b") for _ in range(2)
        ]
        by_product = {s.product_id: s for s in summarize_runs(results, THRESHOLD)}
        self.assertEqual(set(by_product), {"product_a", "product_b"})
        a, b = by_product["product_a"], by_product["product_b"]
        self.assertEqual((a.count, a.run_degraded), (2, True))
        self.assertEqual(a.mean_diff, Decimal("-0.5"))
        self.assertEqual((b.count, b.run_degraded), (2, False))
        self.assertEqual(b.mean_diff, Decimal("0"))


class SummarizeRunsValuesTest(unittest.TestCase):
    def test_sr04_mean_diff_is_average_of_diffs(self) -> None:
        summary = summarize_runs([run_result(3.5, 3.3), run_result(3.5, 3.1)], THRESHOLD)[0]
        self.assertEqual(summary.mean_diff, Decimal("-0.3"))

    def test_sr05_degraded_count_counts_degraded_results(self) -> None:
        results = [run_result(3.5, 3.4), run_result(3.5, 3.0), run_result(3.5, 2.5)]
        self.assertEqual(summarize_runs(results, THRESHOLD)[0].degraded_count, 2)

    def test_sr06_mean_rounding_to_minus_0_30_degrades_run(self) -> None:
        summary = summarize_runs([run_result(3.5, 3.3), run_result(3.5, 3.11)], THRESHOLD)[0]
        self.assertIs(summary.run_degraded, True)

    def test_sr07_mean_rounding_to_minus_0_29_does_not_degrade_run(self) -> None:
        summary = summarize_runs([run_result(3.5, 3.3), run_result(3.5, 3.12)], THRESHOLD)[0]
        self.assertIs(summary.run_degraded, False)

    def test_sr08_degraded_items_do_not_make_run_degraded_if_mean_is_fine(self) -> None:
        results = [run_result(3.5, 3.0), run_result(3.5, 3.6), run_result(3.5, 3.6)]
        summary = summarize_runs(results, THRESHOLD)[0]
        self.assertEqual(summary.degraded_count, 1)
        self.assertIs(summary.run_degraded, False)

    def test_sr09_base_versions_are_unique_and_ascending(self) -> None:
        results = [run_result(3.5, 3.5, base_version=v) for v in ("v1", "v0", "v1")]
        self.assertEqual(summarize_runs(results, THRESHOLD)[0].base_config_versions, ("v0", "v1"))

    def test_sr23_mean_flat_diff_is_average_of_flat_diffs(self) -> None:
        results = [run_result(3.5, 3.3, flat_diff=-0.2), run_result(3.5, 3.5, flat_diff=0.0)]
        summary = summarize_runs(results, THRESHOLD)[0]
        self.assertEqual(summary.mean_flat_diff, Decimal("-0.1"))
        self.assertEqual(summary.mean_diff, Decimal("-0.1"))

    def test_sr25_mean_diff_is_decimal_mean(self) -> None:
        results = [replace(run_result(3.5, 3.5), diff=d_, flat_diff=d_) for d_ in (-0.6, -0.51)]
        summary = summarize_runs(results, THRESHOLD)[0]
        self.assertIsInstance(summary.mean_diff, Decimal)
        self.assertEqual(summary.mean_diff, Decimal("-0.555"))
        self.assertEqual(summary.mean_flat_diff, Decimal("-0.555"))

    def test_sr26_run_judgement_rounds_decimal_mean_without_float(self) -> None:
        diffs = (-0.2949999999999999, -0.295, -0.295)
        results = [replace(run_result(3.5, 3.5), diff=d_, flat_diff=d_) for d_ in diffs]
        self.assertIs(summarize_runs(results, THRESHOLD)[0].run_degraded, False)

    def test_sr24_flat_diff_is_not_used_for_judgement(self) -> None:
        results = [run_result(3.5, 3.5, flat_diff=-0.5) for _ in range(2)]
        summary = summarize_runs(results, THRESHOLD)[0]
        self.assertEqual(summary.mean_flat_diff, Decimal("-0.5"))
        self.assertEqual(summary.mean_diff, Decimal("0"))
        self.assertEqual(summary.degraded_count, 0)
        self.assertIs(summary.run_degraded, False)


class SummarizeRunsOrderTest(unittest.TestCase):
    def test_sr10_newest_execution_first(self) -> None:
        results = [
            run_result(3.5, 3.5, run_id="run-a", executed_at=EXEC_0000),
            run_result(3.5, 3.5, run_id="run-b", executed_at=EXEC_0100),
        ]
        self.assertEqual([s.run_id for s in summarize_runs(results, THRESHOLD)], ["run-b", "run-a"])

    def test_sr11_same_execution_time_orders_by_run_id(self) -> None:
        results = [
            run_result(3.5, 3.5, run_id="run-b", executed_at=EXEC_0000),
            run_result(3.5, 3.5, run_id="run-a", executed_at=EXEC_0000),
        ]
        self.assertEqual([s.run_id for s in summarize_runs(results, THRESHOLD)], ["run-a", "run-b"])

    def test_sr20_same_run_orders_by_product_id(self) -> None:
        results = [run_result(3.5, 3.5, product_id="product_b"), run_result(3.5, 3.5, product_id="product_a")]
        self.assertEqual(
            [s.product_id for s in summarize_runs(results, THRESHOLD)], ["product_a", "product_b"]
        )

    def test_sr21_order_is_time_then_run_id_then_product_id(self) -> None:
        results = [
            run_result(3.5, 3.5, run_id="run-a", executed_at=EXEC_0000, product_id="product_b"),
            run_result(3.5, 3.5, run_id="run-a", executed_at=EXEC_0000, product_id="product_a"),
            run_result(3.5, 3.5, run_id="run-b", executed_at=EXEC_0100, product_id="product_b"),
        ]
        self.assertEqual(
            [(s.run_id, s.product_id) for s in summarize_runs(results, THRESHOLD)],
            [("run-b", "product_b"), ("run-a", "product_a"), ("run-a", "product_b")],
        )


class SummarizeRunsMixedRunTest(CoreInputErrorAssertions):
    def _mixed(self, results, actual, field, run_id="run-1", shown=None) -> None:
        with self.assertRaises(CoreInputError) as cm:
            summarize_runs(results, THRESHOLD)
        values = ", ".join(actual) if shown is None else shown
        self.assertCoreInputError(
            cm, CoreInputErrorCode.MIXED_RUN, None, actual,
            f"1つの run_id に異なる {field} が混ざっています（run_id: {run_id}, 値: {values}）",
        )

    def test_sr14_mixed_kind_is_rejected(self) -> None:
        self._mixed(
            [run_result(3.5, 3.5, kind=CONFIG_CHANGE), run_result(3.5, 3.5, kind=JUDGE_CHANGE)],
            ("config_change", "judge_change"), "kind",
        )

    def test_sr15_mixed_new_config_version_is_rejected(self) -> None:
        self._mixed(
            [run_result(3.5, 3.5, new_version="v3"), run_result(3.5, 3.5, new_version="v2")],
            ("v2", "v3"), "new_config_version",
        )

    def test_sr16_mixed_judge_model_is_rejected(self) -> None:
        common = dict(run_id="run-2", kind=JUDGE_CHANGE, new_version="v1", new_judge_prompt_version="p2")
        self._mixed(
            [run_result(3.5, 3.5, new_judge_model_id="judge-y", **common),
             run_result(3.5, 3.5, new_judge_model_id="judge-x", **common)],
            ("judge-x", "judge-y"), "new_judge_model_id", run_id="run-2",
        )

    def test_sr17_mixed_judge_prompt_is_rejected(self) -> None:
        common = dict(run_id="run-2", kind=JUDGE_CHANGE, new_version="v1", new_judge_model_id="judge-x")
        self._mixed(
            [run_result(3.5, 3.5, new_judge_prompt_version="p3", **common),
             run_result(3.5, 3.5, new_judge_prompt_version="p2", **common)],
            ("p2", "p3"), "new_judge_prompt_version", run_id="run-2",
        )

    def test_sr18_first_mixed_field_in_fixed_order_is_reported(self) -> None:
        self._mixed(
            [run_result(3.5, 3.5, kind=CONFIG_CHANGE, new_version="v2"),
             run_result(3.5, 3.5, kind=JUDGE_CHANGE, new_version="v1")],
            ("config_change", "judge_change"), "kind",
        )

    def test_sr27_mixed_execution_time_is_rejected(self) -> None:
        self._mixed(
            [run_result(3.5, 3.5, executed_at=EXEC_0100, product_id="product_a"),
             run_result(3.5, 3.5, executed_at=EXEC_0000, product_id="product_b")],
            (EXEC_0000, EXEC_0100), "executed_at_utc",
            shown="2026-11-27T00:00:00+00:00, 2026-11-27T01:00:00+00:00",
        )

    def test_sr28_new_config_version_is_checked_before_execution_time(self) -> None:
        self._mixed(
            [run_result(3.5, 3.5, new_version="v3", executed_at=EXEC_0100),
             run_result(3.5, 3.5, new_version="v2", executed_at=EXEC_0000)],
            ("v2", "v3"), "new_config_version",
        )

    def test_sr22_mixed_kind_across_products_is_rejected_per_run_id(self) -> None:
        self._mixed(
            [run_result(3.5, 3.5, product_id="product_a", kind=CONFIG_CHANGE),
             run_result(3.5, 3.5, product_id="product_b", kind=JUDGE_CHANGE)],
            ("config_change", "judge_change"), "kind",
        )


# --- SR-13: D-41 のテストセット10件と4パターン ----------------------------------

# (正解, 基準, 新)。正解が True なら劣化系。
D41_SET = (
    (False, 4.0, 4.0), (False, 3.5, 3.6), (False, 3.0, 2.8), (False, 3.8, 3.5), (False, 3.5, 3.205),
    (True, 3.5, 3.0), (True, 3.5, 2.9), (True, 4.0, 3.6), (True, 3.5, 3.21), (True, 3.5, 3.2125),
)


def count_patterns(rows) -> dict[str, int]:
    """テスト側の補助関数: 正解ラベルと is_degraded を突き合わせて4パターンを数える（D-12）。"""
    counts = {"陽性": 0, "陰性": 0, "偽陽性": 0, "偽陰性": 0}
    for actually_degraded, result in rows:
        judged = is_degraded(result.diff, THRESHOLD)
        if actually_degraded:
            counts["陽性" if judged else "偽陰性"] += 1
        else:
            counts["偽陽性" if judged else "陰性"] += 1
    return counts


class SummarizeRunsD41Test(unittest.TestCase):
    def test_sr13_d41_set_gives_5_degraded_and_run_not_degraded(self) -> None:
        rows = [(label, run_result(base, new)) for label, base, new in D41_SET]
        summary = summarize_runs([r for _, r in rows], THRESHOLD)[0]
        self.assertEqual(summary.count, 10)
        self.assertEqual(summary.degraded_count, 5)
        self.assertEqual(summary.mean_diff, Decimal("-0.27725"))
        self.assertIs(summary.run_degraded, False)
        self.assertEqual(count_patterns(rows), {"陽性": 3, "陰性": 3, "偽陽性": 2, "偽陰性": 2})


if __name__ == "__main__":
    unittest.main()
