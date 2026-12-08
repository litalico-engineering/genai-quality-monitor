"""劣化検知（check_* ×4・detect）の単体テスト。

ケースは docs/test/unit_test_aggregation_detection.md の 5-5〜5-10（DT）。
5-5〜5-9 は aggregate_daily を通さず、DailyAggregate を直接組み立てて渡す（agg()）。
5-10（運用開始の直後）だけは aggregate_daily → detect を通す。
異常検知 Config は既定値（floor 3.2、差 −0.3、率 0.03）。
Alert.message と CriterionResult.detail は見せ方の文言なので確かめない（D-24）。
"""

from __future__ import annotations

import unittest
from datetime import timedelta
from decimal import Decimal

from genai_quality_monitor.core.aggregation import aggregate_daily
from genai_quality_monitor.core.detection import (
    check_below_floor,
    check_gradual_decline,
    check_hard_gate_spike,
    check_sudden_drop,
    detect,
)
from genai_quality_monitor.core.models import (
    AlertKind,
    CriterionResult,
    CriterionStatus,
    DetectionConfig,
)

from .core_fixtures import BASE_DATE, agg, d, ev

CFG = DetectionConfig()
FIRED = CriterionStatus.FIRED
NOT_FIRED = CriterionStatus.NOT_FIRED
SKIPPED = CriterionStatus.SKIPPED
KINDS = (
    AlertKind.BELOW_FLOOR,
    AlertKind.GRADUAL_DECLINE,
    AlertKind.SUDDEN_DROP,
    AlertKind.HARD_GATE_SPIKE,
)


class CriterionAssertions(unittest.TestCase):
    def assertCriterion(
        self, result: CriterionResult, status: CriterionStatus, value: float | None
    ) -> None:
        self.assertEqual(result.status, status)
        if value is None:
            self.assertIsNone(result.value)
        else:
            self.assertAlmostEqual(result.value, value, places=9)


# --- 5-5. ① check_below_floor -------------------------------------------------


class CheckBelowFloorTest(CriterionAssertions):
    def test_dt01_rounded_3_19_fires(self) -> None:
        self.assertCriterion(check_below_floor(agg(b=(10, 31.94)), CFG), FIRED, 3.194)

    def test_dt02_3_195_rounds_to_3_20_and_does_not_fire(self) -> None:
        self.assertCriterion(check_below_floor(agg(b=(10, 31.95)), CFG), NOT_FIRED, 3.195)

    def test_dt03_exactly_3_2_does_not_fire(self) -> None:
        self.assertCriterion(check_below_floor(agg(b=(10, 32.0)), CFG), NOT_FIRED, 3.2)

    def test_dt04_empty_b_is_skipped(self) -> None:
        self.assertCriterion(check_below_floor(agg(b=(0, 0.0)), CFG), SKIPPED, None)

    def test_dt31_average_is_rounded_from_decimal_not_via_float(self) -> None:
        # 86.26499999999999 / 27 = 3.19499999999999962… は 3.19 で発火する。
        # float の平均にすると 3.195 になり、丸めて 3.20 で発火しなくなる（D-67）。
        result = check_below_floor(agg(b=(27, 86.26499999999999)), CFG)
        self.assertCriterion(result, FIRED, 3.195)


# --- 5-6. ② check_gradual_decline ---------------------------------------------


class CheckGradualDeclineTest(CriterionAssertions):
    def test_dt05_exactly_minus_0_30_fires(self) -> None:
        result = check_gradual_decline(agg(b=(10, 35.0), d_=(10, 38.0)), CFG)
        self.assertCriterion(result, FIRED, -0.3)

    def test_dt06_minus_0_29_does_not_fire(self) -> None:
        result = check_gradual_decline(agg(b=(100, 351.0), d_=(10, 38.0)), CFG)
        self.assertCriterion(result, NOT_FIRED, -0.29)

    def test_dt07_empty_b_is_skipped(self) -> None:
        self.assertCriterion(check_gradual_decline(agg(b=(0, 0.0), d_=(1, 3.8)), CFG), SKIPPED, None)

    def test_dt08_empty_d_is_skipped(self) -> None:
        self.assertCriterion(check_gradual_decline(agg(b=(1, 3.5), d_=(0, 0.0)), CFG), SKIPPED, None)

    def test_dt25_decimal_minus_0_295_rounds_to_minus_0_30_and_fires(self) -> None:
        result = check_gradual_decline(agg(b=(200, 641.0), d_=(10, 35.0)), CFG)
        self.assertCriterion(result, FIRED, -0.295)

    def test_dt32_averages_are_not_rounded_via_float(self) -> None:
        # [B] 28.845000000000002 / 9 = 3.20500000000000022… なので差は −0.29499… → −0.29 で発火しない。
        # float の平均にすると 3.205 になり、差 −0.295 → −0.30 で発火してしまう（D-67）。
        result = check_gradual_decline(agg(b=(9, 28.845000000000002), d_=(1, 3.5)), CFG)
        self.assertCriterion(result, NOT_FIRED, -0.295)


# --- 5-7. ③ check_sudden_drop -------------------------------------------------


class CheckSuddenDropTest(CriterionAssertions):
    def test_dt09_exactly_minus_0_30_fires(self) -> None:
        self.assertCriterion(check_sudden_drop(agg(a=(1, 3.2, 0), c=(1, 3.5)), CFG), FIRED, -0.3)

    def test_dt10_minus_0_29_does_not_fire(self) -> None:
        self.assertCriterion(check_sudden_drop(agg(a=(1, 3.21, 0), c=(1, 3.5)), CFG), NOT_FIRED, -0.29)

    def test_dt11_empty_a_is_skipped(self) -> None:
        self.assertCriterion(check_sudden_drop(agg(a=(0, 0.0, 0), c=(1, 3.5)), CFG), SKIPPED, None)

    def test_dt12_empty_c_is_skipped(self) -> None:
        self.assertCriterion(check_sudden_drop(agg(a=(1, 3.2, 0), c=(0, 0.0)), CFG), SKIPPED, None)

    def test_dt26_decimal_minus_0_295_rounds_to_minus_0_30_and_fires(self) -> None:
        result = check_sudden_drop(agg(a=(200, 641.0, 0), c=(10, 35.0)), CFG)
        self.assertCriterion(result, FIRED, -0.295)

    def test_dt33_daily_score_is_not_rounded_via_float(self) -> None:
        # ③も同じ。[A] の日次スコア 3.20500000000000022… − 3.5 は −0.29 で発火しない（D-67）。
        result = check_sudden_drop(agg(a=(9, 28.845000000000002, 0), c=(1, 3.5)), CFG)
        self.assertCriterion(result, NOT_FIRED, -0.295)


# --- 5-8. ④ check_hard_gate_spike ---------------------------------------------


class CheckHardGateSpikeTest(CriterionAssertions):
    def test_dt13_1_of_29_is_3_45_percent_and_fires(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(29, 0.0, 1)), CFG), FIRED, 0.0344827586)

    def test_dt14_exactly_3_00_percent_does_not_fire(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(100, 0.0, 3)), CFG), NOT_FIRED, 0.03)

    def test_dt15_3_004_percent_rounds_to_3_00_and_does_not_fire(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(25000, 0.0, 751)), CFG), NOT_FIRED, 0.03004)

    def test_dt16_3_01_percent_fires(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(10000, 0.0, 301)), CFG), FIRED, 0.0301)

    def test_dt17_empty_a_is_skipped(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(0, 0.0, 0)), CFG), SKIPPED, None)

    def test_dt23_exactly_3_005_percent_rounds_up_and_fires(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(20000, 0.0, 601)), CFG), FIRED, 0.03005)

    def test_dt24_3_0045_percent_from_counts_does_not_fire(self) -> None:
        self.assertCriterion(
            check_hard_gate_spike(agg(a=(200000, 0.0, 6009)), CFG), NOT_FIRED, 0.030045
        )


# --- 5-9. detect --------------------------------------------------------------


class DetectTest(CriterionAssertions):
    def test_dt18_always_returns_four_results_in_order(self) -> None:
        result = detect(agg(a=(10, 40.0, 0), b=(1, 4.0), c=(1, 4.0), d_=(1, 4.0)), CFG)
        self.assertEqual(tuple(c.kind for c in result.criteria), KINDS)
        self.assertEqual([c.status for c in result.criteria], [NOT_FIRED] * 4)
        self.assertEqual(result.alerts, ())

    def test_dt19_skipped_criteria_are_kept_and_not_alerted(self) -> None:
        result = detect(agg(a=(0, 0.0, 0), b=(1, 4.0), c=(1, 4.0), d_=(1, 4.0)), CFG)
        self.assertEqual(len(result.criteria), 4)
        self.assertEqual(
            [c.status for c in result.criteria], [NOT_FIRED, NOT_FIRED, SKIPPED, SKIPPED]
        )
        self.assertEqual(result.alerts, ())

    def test_dt20_criteria_fire_independently(self) -> None:
        result = detect(agg(a=(0, 0.0, 0), b=(1, 3.15), d_=(1, 3.5)), CFG)
        self.assertEqual([c.status for c in result.criteria], [FIRED, FIRED, SKIPPED, SKIPPED])
        self.assertAlmostEqual(result.criteria[1].value, -0.35, places=9)
        self.assertEqual(
            [a.kind for a in result.alerts], [AlertKind.BELOW_FLOOR, AlertKind.GRADUAL_DECLINE]
        )

    def test_dt21_alert_carries_kind_date_product_raw_value_and_threshold(self) -> None:
        result = detect(agg(b=(10, 31.94), product_id="p1"), CFG)
        self.assertEqual(len(result.alerts), 1)
        alert = result.alerts[0]
        self.assertEqual(alert.kind, AlertKind.BELOW_FLOOR)
        self.assertEqual(alert.target_date, BASE_DATE)
        self.assertAlmostEqual(alert.value, 3.194, places=9)
        self.assertEqual(alert.threshold, 3.2)
        self.assertEqual(alert.product_id, "p1")

    def test_dt22_single_evaluation_day_is_judged(self) -> None:
        result = detect(agg(a=(1, 0.0, 1), c=(1, 4.0)), CFG)
        sudden, spike = result.criteria[2], result.criteria[3]
        self.assertCriterion(sudden, FIRED, -4.0)
        self.assertCriterion(spike, FIRED, 1.0)

    def assertAlert(self, alert, kind: AlertKind, value: float, threshold: float) -> None:
        self.assertEqual(alert.kind, kind)
        self.assertEqual(alert.target_date, BASE_DATE)
        self.assertAlmostEqual(alert.value, value, places=9)
        self.assertEqual(alert.threshold, threshold)
        self.assertEqual(alert.product_id, "p1")

    def test_dt42_gradual_alert_carries_raw_diff_and_threshold(self) -> None:
        result = detect(agg(b=(200, 641.0), d_=(10, 35.0)), CFG)
        self.assertEqual(len(result.alerts), 1)
        self.assertAlert(result.alerts[0], AlertKind.GRADUAL_DECLINE, -0.295, -0.3)

    def test_dt43_sudden_alert_carries_raw_diff_and_threshold(self) -> None:
        result = detect(agg(a=(200, 641.0, 0), c=(10, 35.0)), CFG)
        self.assertEqual(len(result.alerts), 1)
        self.assertAlert(result.alerts[0], AlertKind.SUDDEN_DROP, -0.295, -0.3)

    def test_dt44_hard_gate_alert_carries_rate_not_percent(self) -> None:
        # value・threshold はどちらも率（0.0344…・0.03）。百分率（3.45・3.00）にしない。
        result = detect(agg(a=(29, 0.0, 1)), CFG)
        self.assertEqual(len(result.alerts), 1)
        self.assertAlert(result.alerts[0], AlertKind.HARD_GATE_SPIKE, 1 / 29, 0.03)

    def test_dt45_result_carries_product_and_base_date_without_alerts(self) -> None:
        other_day = d(11, 27)
        result = detect(agg(product_id="p2", base_date=other_day), CFG)
        self.assertEqual((result.product_id, result.base_date), ("p2", other_day))
        self.assertEqual(result.alerts, ())


# --- 判定で比べた値（D-72）----------------------------------------------------
# レポートはこの値をそのまま出すので、丸めた Decimal で持つことを確かめる。


class ComparedValueTest(unittest.TestCase):
    def assertCompared(self, result: CriterionResult, value: str | None, threshold: str) -> None:
        if value is None:
            self.assertIsNone(result.compared_value)
        else:
            self.assertIsInstance(result.compared_value, Decimal)
            self.assertEqual(str(result.compared_value), value)
        self.assertIsInstance(result.compared_threshold, Decimal)
        self.assertEqual(str(result.compared_threshold), threshold)

    def test_dt46_below_floor_carries_rounded_decimal_average(self) -> None:
        result = check_below_floor(agg(b=(27, 86.26499999999999)), CFG)
        self.assertEqual(result.status, FIRED)
        self.assertCompared(result, "3.19", "3.20")

    def test_dt47_gradual_decline_carries_rounded_decimal_diff(self) -> None:
        result = check_gradual_decline(agg(b=(200, 641.0), d_=(10, 35.0)), CFG)
        self.assertCompared(result, "-0.30", "-0.30")
        self.assertAlmostEqual(result.value, -0.295, places=9)

    def test_dt48_hard_gate_spike_compares_percentages(self) -> None:
        result = check_hard_gate_spike(agg(a=(29, 0.0, 1)), CFG)
        self.assertCompared(result, "3.45", "3.00")

    def test_dt49_skipped_has_no_compared_value_but_has_threshold(self) -> None:
        result = check_hard_gate_spike(agg(a=(0, 0.0, 0)), CFG)
        self.assertEqual(result.status, SKIPPED)
        self.assertCompared(result, None, "3.00")


# --- 5-9b. 既定以外の閾値 ------------------------------------------------------
# 既定値（floor 3.2、差 −0.3、率 0.03）では逆の結果になる値を選び、閾値を Config から
# 読んでいることを確かめる（既定値を書き込んだ実装なら落ちる）。

CFG_ALT = DetectionConfig(
    floor=3.5, gradual_threshold=-0.5, sudden_threshold=-0.5, hard_gate_rate_threshold=0.05
)


class NonDefaultThresholdTest(CriterionAssertions):
    def test_dt34_below_floor_uses_configured_floor(self) -> None:
        # 3.49 は既定の floor 3.2 なら発火しない。
        self.assertCriterion(check_below_floor(agg(b=(100, 349.0)), CFG_ALT), FIRED, 3.49)

    def test_dt35_exactly_configured_floor_does_not_fire(self) -> None:
        self.assertCriterion(check_below_floor(agg(b=(10, 35.0)), CFG_ALT), NOT_FIRED, 3.5)

    def test_dt36_gradual_uses_configured_threshold(self) -> None:
        result = check_gradual_decline(agg(b=(10, 30.0), d_=(10, 35.0)), CFG_ALT)
        self.assertCriterion(result, FIRED, -0.5)

    def test_dt37_gradual_above_configured_threshold_does_not_fire(self) -> None:
        # −0.49 は既定の −0.3 なら発火する。
        result = check_gradual_decline(agg(b=(100, 301.0), d_=(10, 35.0)), CFG_ALT)
        self.assertCriterion(result, NOT_FIRED, -0.49)

    def test_dt38_sudden_uses_configured_threshold(self) -> None:
        result = check_sudden_drop(agg(a=(1, 3.0, 0), c=(1, 3.5)), CFG_ALT)
        self.assertCriterion(result, FIRED, -0.5)

    def test_dt39_sudden_above_configured_threshold_does_not_fire(self) -> None:
        # −0.49 は既定の −0.3 なら発火する。
        result = check_sudden_drop(agg(a=(100, 301.0, 0), c=(1, 3.5)), CFG_ALT)
        self.assertCriterion(result, NOT_FIRED, -0.49)

    def test_dt40_hard_gate_uses_configured_rate(self) -> None:
        self.assertCriterion(check_hard_gate_spike(agg(a=(10000, 0.0, 501)), CFG_ALT), FIRED, 0.0501)

    def test_dt41_exactly_configured_rate_does_not_fire(self) -> None:
        # 5.00% は既定の 3% なら発火する。
        self.assertCriterion(check_hard_gate_spike(agg(a=(100, 0.0, 5)), CFG_ALT), NOT_FIRED, 0.05)


# --- 5-10. 運用開始の直後（aggregate_daily → detect）---------------------------


def one_per_day(first_day_back: int, scores: dict[int, float] | None = None) -> list:
    """基準日の first_day_back 日前から基準日まで、各日に1件ずつ評価を作る（既定 4.0）。"""
    scores = scores or {}
    return [
        ev(BASE_DATE - timedelta(days=back), scores.get(back, 4.0))
        for back in range(first_day_back, -1, -1)
    ]


class EarlyOperationTest(CriterionAssertions):
    def _run(self, records: list):
        aggregate = aggregate_daily(records, "p1", BASE_DATE, 7)
        return aggregate, detect(aggregate, CFG)

    def test_dt27_day_7_has_empty_d_so_gradual_is_skipped(self) -> None:
        aggregate, result = self._run(one_per_day(6))
        self.assertEqual(aggregate.d.eval_count, 0)
        self.assertEqual(
            [c.status for c in result.criteria], [NOT_FIRED, SKIPPED, NOT_FIRED, NOT_FIRED]
        )
        self.assertIsNone(result.criteria[1].value)

    def test_dt28_day_8_judges_gradual_with_partial_d(self) -> None:
        aggregate, result = self._run(one_per_day(7))
        self.assertEqual(aggregate.d.eval_count, 1)
        self.assertEqual((aggregate.d.start, aggregate.d.end), (d(11, 13), d(11, 19)))
        self.assertCriterion(result.criteria[1], NOT_FIRED, 0.0)

    def test_dt29_day_1_has_empty_c_so_sudden_is_skipped(self) -> None:
        _, result = self._run([ev(BASE_DATE, 4.0)])
        below, gradual, sudden, spike = result.criteria
        self.assertCriterion(below, NOT_FIRED, 4.0)
        self.assertEqual(gradual.status, SKIPPED)
        self.assertEqual(sudden.status, SKIPPED)
        self.assertCriterion(spike, NOT_FIRED, 0.0)

    def test_dt30_day_2_judges_sudden_with_one_day_c(self) -> None:
        aggregate, result = self._run([ev(d(11, 25), 4.0), ev(BASE_DATE, 3.7)])
        self.assertEqual(aggregate.c.eval_count, 1)
        below, gradual, sudden, _ = result.criteria
        self.assertCriterion(sudden, FIRED, -0.3)
        self.assertEqual(gradual.status, SKIPPED)
        self.assertCriterion(below, NOT_FIRED, 3.85)


if __name__ == "__main__":
    unittest.main()
