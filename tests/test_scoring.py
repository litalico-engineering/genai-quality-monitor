"""総合品質スコア化（正常系・ハードゲート）の単体テスト。

ケースは docs/test/unit_test_scoring.md の 5-1〜5-6
（HG・N・B・IH・PS・SO・EX）。期待値は ScoreResult の5項目
（adjusted / flat / hard_gate / adjusted_unclamped / flat_unclamped）をすべて確かめる。
"""

from __future__ import annotations

import unittest

from genai_quality_monitor.core.models import ScoredJudgement, ScoreResult
from genai_quality_monitor.core.scoring import (
    compute_total_score,
    is_hard_gate,
    penalty_score,
    score_one,
)

from .core_fixtures import (
    CONFIG_F,
    CONFIG_T,
    FIVE_LEVEL,
    QC_IDS,
    TERNARY,
    eligible,
    labels_b,
    labels_b5,
    missing_qc,
    product_config,
    raw,
    scores,
    weights,
)


class ScoreResultAssertions(unittest.TestCase):
    def assertScoreResult(
        self,
        result: ScoreResult,
        adjusted: float,
        flat: float,
        hard_gate: bool,
        adjusted_unclamped: float | None,
        flat_unclamped: float | None,
    ) -> None:
        self.assertAlmostEqual(result.adjusted_score, adjusted, places=9)
        self.assertAlmostEqual(result.flat_score, flat, places=9)
        self.assertIs(result.hard_gate_triggered, hard_gate)
        for actual, expected in (
            (result.adjusted_score_unclamped, adjusted_unclamped),
            (result.flat_score_unclamped, flat_unclamped),
        ):
            if expected is None:
                self.assertIsNone(actual)
            else:
                self.assertAlmostEqual(actual, expected, places=9)

    def assertScored(self, outcome: object, *expected: object) -> ScoredJudgement:
        self.assertIsInstance(outcome, ScoredJudgement)
        self.assertScoreResult(outcome.result, *expected)
        return outcome


# --- 5-1. compute_total_score: ハードゲート -----------------------------------


class ComputeTotalScoreHardGateTest(ScoreResultAssertions):
    def test_hg01_eligible_zero_triggers_hard_gate(self) -> None:
        result = compute_total_score(scores({"QC-01": 0.0}), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, True, None, None)

    def test_hg02_score_0_1_goes_to_penalty_not_hard_gate(self) -> None:
        result = compute_total_score(scores({"QC-01": 0.1}), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, False, -3.605, -3.605)

    def test_hg03_eligible_zero_on_qc_03_triggers_hard_gate(self) -> None:
        result = compute_total_score(scores({"QC-03": 0.0}), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, True, None, None)

    def test_hg04_ineligible_zero_neither_gates_nor_penalizes(self) -> None:
        result = compute_total_score(scores({"QC-03": 0.0}), eligible(("QC-03",)), weights())
        self.assertScoreResult(result, 4.0, 4.0, False, 4.0, 4.0)

    def test_hg05_minimum_weight_does_not_prevent_hard_gate(self) -> None:
        result = compute_total_score(scores({"QC-01": 0.0}), eligible(), weights({"QC-01": 0.1}))
        self.assertScoreResult(result, 0.0, 0.0, True, None, None)

    def test_hg06_minimum_weight_with_0_1_passes_and_lightens_adjusted(self) -> None:
        result = compute_total_score(scores({"QC-01": 0.1}), eligible(), weights({"QC-01": 0.1}))
        self.assertScoreResult(result, 3.2395, 0.0, False, 3.2395, -3.605)

    def test_hg07_many_zeros_give_same_hard_gate(self) -> None:
        result = compute_total_score({qc: 0.0 for qc in QC_IDS}, eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, True, None, None)


# --- 5-2. compute_total_score: 正常系 -----------------------------------------


class ComputeTotalScoreNormalTest(ScoreResultAssertions):
    def test_n01_no_penalty_gives_upper_bound_4_0(self) -> None:
        self.assertScoreResult(compute_total_score(scores(), eligible(), weights()), 4.0, 4.0, False, 4.0, 4.0)

    def test_n02_single_axis_penalty_is_subtracted(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0}), eligible(), weights())
        self.assertScoreResult(result, 2.0, 2.0, False, 2.0, 2.0)

    def test_n03_penalties_of_many_axes_are_summed(self) -> None:
        result = compute_total_score(
            scores({"QC-01": 3.0, "QC-02": 3.0, "QC-03": 3.0}), eligible(), weights()
        )
        self.assertScoreResult(result, 2.5, 2.5, False, 2.5, 2.5)

    def test_n04_negative_value_is_clamped_and_kept_unclamped(self) -> None:
        result = compute_total_score(scores({"QC-01": 1.0, "QC-02": 1.0}), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, False, -5.0, -5.0)

    def test_n05_weight_affects_adjusted_only(self) -> None:
        result = compute_total_score(scores({"QC-01": 3.0}), eligible(), weights({"QC-01": 2.0}))
        self.assertScoreResult(result, 3.0, 3.5, False, 3.0, 3.5)

    def test_n06_decimal_weight_follows_formula(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0}), eligible(), weights({"QC-01": 1.5}))
        self.assertScoreResult(result, 1.0, 2.0, False, 1.0, 2.0)

    def test_n07_ineligible_qc_is_not_penalized(self) -> None:
        result = compute_total_score(scores({"QC-02": 2.0}), eligible(("QC-02",)), weights())
        self.assertScoreResult(result, 4.0, 4.0, False, 4.0, 4.0)


# --- 5-3. compute_total_score: 下限の境界値 -----------------------------------


class ComputeTotalScoreLowerBoundTest(ScoreResultAssertions):
    def test_b01_exactly_zero_is_kept_and_not_hard_gate(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0, "QC-02": 2.0}), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, False, 0.0, 0.0)

    def test_b02_slightly_above_zero_is_kept(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0, "QC-02": 2.1}), eligible(), weights())
        self.assertScoreResult(result, 0.195, 0.195, False, 0.195, 0.195)

    def test_b03_slightly_below_zero_is_clamped(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0, "QC-02": 1.9}), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, False, -0.205, -0.205)


# --- 5-4. サブ関数 ------------------------------------------------------------


class IsHardGateTest(unittest.TestCase):
    def test_ih01_eligible_zero_is_true(self) -> None:
        self.assertIs(is_hard_gate(scores({"QC-01": 0.0}), eligible()), True)

    def test_ih02_score_0_1_is_false(self) -> None:
        self.assertIs(is_hard_gate(scores({"QC-01": 0.1}), eligible()), False)

    def test_ih03_ineligible_zero_is_false(self) -> None:
        self.assertIs(is_hard_gate(scores({"QC-01": 0.0}), eligible(("QC-01",))), False)

    def test_ih04_0_004_rounds_to_zero_and_is_true(self) -> None:
        self.assertIs(is_hard_gate(scores({"QC-01": 0.004}), eligible()), True)

    def test_ih05_0_005_rounds_to_0_01_and_is_false(self) -> None:
        self.assertIs(is_hard_gate(scores({"QC-01": 0.005}), eligible()), False)


class PenaltyScoreSubFunctionTest(unittest.TestCase):
    def test_ps01_returns_negative_without_clamping(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 1.0, "QC-02": 1.0}), eligible(), weights()), -5.0, places=9
        )

    def test_ps02_ineligible_qc_is_left_out(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 1.0}), eligible(("QC-01",)), weights()), 4.0, places=9
        )

    def test_ps03_weight_multiplies_penalty(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 3.0}), eligible(), weights({"QC-01": 2.0})), 3.0, places=9
        )


# --- 5-5. score_one: ラベルからハードゲートに届くか ---------------------------


class ScoreOneHardGateTest(ScoreResultAssertions):
    def test_so01_ternary_critical_triggers_hard_gate(self) -> None:
        outcome = score_one(raw(labels_b({"QC-01": "critical"})), CONFIG_T)
        self.assertScored(outcome, 0.0, 0.0, True, None, None)

    def test_so02_ternary_warning_does_not_trigger_hard_gate(self) -> None:
        outcome = score_one(raw(labels_b({"QC-01": "warning"})), CONFIG_T)
        self.assertScored(outcome, 2.0, 2.0, False, 2.0, 2.0)

    def test_so03_five_level_1_triggers_hard_gate(self) -> None:
        outcome = score_one(raw(labels_b5({"QC-01": 1}), output_format="five_level"), CONFIG_F)
        self.assertScored(outcome, 0.0, 0.0, True, None, None)

    def test_so04_five_level_2_does_not_trigger_hard_gate(self) -> None:
        outcome = score_one(raw(labels_b5({"QC-01": 2}), output_format="five_level"), CONFIG_F)
        self.assertScored(outcome, 0.0, 0.0, False, -0.5, -0.5)

    def test_so05_mapping_critical_to_0_5_avoids_hard_gate(self) -> None:
        config = product_config(normalization=TERNARY | {"critical": 0.5})
        outcome = score_one(raw(labels_b({"QC-01": "critical"})), config)
        self.assertScored(outcome, 0.0, 0.0, False, -2.125, -2.125)

    def test_so06_ineligible_by_override_critical_does_not_trigger(self) -> None:
        config = product_config(eligible={"QC-01": False})
        outcome = score_one(raw(labels_b({"QC-01": "critical"})), config)
        self.assertScored(outcome, 4.0, 4.0, False, 4.0, 4.0)

    def test_so07_missing_ineligible_qc_passes_with_none_score(self) -> None:
        config = product_config(eligible={"QC-05": False})
        outcome = score_one(raw(labels_b(drop=("QC-05",))), config)
        scored = self.assertScored(outcome, 4.0, 4.0, False, 4.0, 4.0)
        self.assertIsNone(scored.qc_scores["QC-05"])

    def test_so08_missing_eligible_qc_is_error_not_zero(self) -> None:
        self.assertEqual(score_one(raw(labels_b(drop=("QC-05",))), CONFIG_T), missing_qc("QC-05"))

    def test_so09_five_level_1_on_ineligible_qc_does_not_trigger(self) -> None:
        config = product_config(
            judge_output_format="five_level", normalization=FIVE_LEVEL, eligible={"QC-01": False}
        )
        outcome = score_one(raw(labels_b5({"QC-01": 1}), output_format="five_level"), config)
        self.assertScored(outcome, 4.0, 4.0, False, 4.0, 4.0)

    def test_so10_v1_weight_1_2_base_side_of_minus_0_30(self) -> None:
        config = product_config(weights={"QC-01": 1.2})
        outcome = score_one(raw(labels_b({"QC-01": "warning"})), config)
        self.assertScored(outcome, 1.6, 2.0, False, 1.6, 2.0)

    def test_so11_v2_warning_2_5_weight_2_4_new_side_of_minus_0_30(self) -> None:
        config = product_config(normalization=TERNARY | {"warning": 2.5}, weights={"QC-01": 2.4})
        outcome = score_one(raw(labels_b({"QC-01": "warning"})), config)
        self.assertScored(outcome, 1.3, 2.875, False, 1.3, 2.875)

    def test_so12_v1_weight_0_7_base_side_of_minus_0_29(self) -> None:
        config = product_config(weights={"QC-01": 0.7})
        outcome = score_one(raw(labels_b({"QC-01": "warning"})), config)
        self.assertScored(outcome, 2.6, 2.0, False, 2.6, 2.0)

    def test_so13_v2_weight_1_5_new_side_of_minus_0_29(self) -> None:
        config = product_config(normalization=TERNARY | {"warning": 2.5}, weights={"QC-01": 1.5})
        outcome = score_one(raw(labels_b({"QC-01": "warning"})), config)
        self.assertScored(outcome, 2.3125, 2.875, False, 2.3125, 2.875)


# --- 5-6. 説明用の表と同じ入力 ------------------------------------------------


def from_list(values: list[float]) -> dict[str, float]:
    return dict(zip(QC_IDS, values, strict=True))


class ExplanationTableTest(ScoreResultAssertions):
    def test_ex01_normal_gives_4_0(self) -> None:
        result = compute_total_score(from_list([4.0, 4.0, 4.0, 4.0, 4.0]), eligible(), weights())
        self.assertScoreResult(result, 4.0, 4.0, False, 4.0, 4.0)

    def test_ex02_single_axis_degradation_gives_2_0(self) -> None:
        result = compute_total_score(from_list([2.0, 4.0, 4.0, 4.0, 4.0]), eligible(), weights())
        self.assertScoreResult(result, 2.0, 2.0, False, 2.0, 2.0)

    def test_ex03_two_axes_degradation_gives_exactly_zero_not_hard_gate(self) -> None:
        result = compute_total_score(from_list([2.0, 4.0, 4.0, 2.0, 4.0]), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, False, 0.0, 0.0)

    def test_ex04_fatal_degradation_is_hard_gate(self) -> None:
        result = compute_total_score(from_list([4.0, 0.0, 4.0, 4.0, 4.0]), eligible(), weights())
        self.assertScoreResult(result, 0.0, 0.0, True, None, None)


if __name__ == "__main__":
    unittest.main()
