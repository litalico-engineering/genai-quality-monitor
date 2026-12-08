"""減点合算計算・フラットスコアの単体テスト。

ケースは docs/test/unit_test_penalty_flat.md の 5-1〜5-6（PN・FL・CL・DC）。
CL は本物の penalty_score を mock.patch(wraps=...) で包み、呼び出しを確かめる
（compute_total_score は penalty_score を scoring モジュールの名前で呼ぶ約束）。
"""

from __future__ import annotations

import unittest
from unittest import mock

from genai_quality_monitor.core import scoring
from genai_quality_monitor.core.rounding import round_for_compare
from genai_quality_monitor.core.scoring import compute_total_score, penalty_score

from .core_fixtures import QC_IDS, eligible, scores, weights


class PenaltyScoreFormulaTest(unittest.TestCase):
    def test_pn01_no_penalty_gives_4_0(self) -> None:
        self.assertAlmostEqual(penalty_score(scores(), eligible(), weights()), 4.0, places=9)

    def test_pn02_gap_1_0_costs_0_5(self) -> None:
        self.assertAlmostEqual(penalty_score(scores({"QC-01": 3.0}), eligible(), weights()), 3.5, places=9)

    def test_pn03_double_gap_costs_four_times(self) -> None:
        self.assertAlmostEqual(penalty_score(scores({"QC-01": 2.0}), eligible(), weights()), 2.0, places=9)

    def test_pn04_penalties_of_axes_are_added(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 3.0, "QC-02": 3.0}), eligible(), weights()), 3.0, places=9
        )

    def test_pn05_each_gap_is_squared_before_adding(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 3.0, "QC-02": 2.0}), eligible(), weights()), 1.5, places=9
        )

    def test_pn06_returns_negative_without_clamping(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 1.0, "QC-02": 1.0}), eligible(), weights()), -5.0, places=9
        )

    def test_pn07_worst_non_gate_input_is_computed_as_is(self) -> None:
        self.assertAlmostEqual(
            penalty_score({qc: 0.1 for qc in QC_IDS}, eligible(), weights()), -34.025, places=9
        )

    def test_pn08_zero_score_is_not_hard_gated_here(self) -> None:
        self.assertAlmostEqual(penalty_score(scores({"QC-01": 0.0}), eligible(), weights()), -4.0, places=9)


class PenaltyScoreWeightTest(unittest.TestCase):
    def test_pn09_weight_2_0_doubles_penalty(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 3.0}), eligible(), weights({"QC-01": 2.0})), 3.0, places=9
        )

    def test_pn10_weight_0_5_halves_penalty(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 2.0}), eligible(), weights({"QC-01": 0.5})), 3.0, places=9
        )

    def test_pn11_minimum_weight_0_1_still_penalizes(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 2.0}), eligible(), weights({"QC-01": 0.1})), 3.8, places=9
        )

    def test_pn12_large_weight_makes_medium_degradation_negative(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 2.3}), eligible(), weights({"QC-01": 3.0})), -0.335, places=9
        )

    def test_pn15_weights_are_not_divided_by_their_total(self) -> None:
        all_two = {qc: 2.0 for qc in QC_IDS}
        self.assertAlmostEqual(penalty_score(scores({"QC-01": 3.0}), eligible(), all_two), 3.0, places=9)

    def test_pn16_not_divided_by_number_of_eligible_qcs(self) -> None:
        self.assertAlmostEqual(
            penalty_score({qc: 3.0 for qc in QC_IDS}, eligible(), weights()), 1.5, places=9
        )


class PenaltyScoreEligibilityTest(unittest.TestCase):
    def test_pn13_ineligible_qc_is_left_out_even_with_large_weight(self) -> None:
        self.assertAlmostEqual(
            penalty_score(scores({"QC-01": 2.0}), eligible(("QC-01",)), weights({"QC-01": 3.0})),
            4.0,
            places=9,
        )

    def test_pn14_single_eligible_axis_is_used_alone(self) -> None:
        low_others = {qc: 1.0 for qc in QC_IDS} | {"QC-01": 3.0}
        self.assertAlmostEqual(
            penalty_score(low_others, eligible(("QC-02", "QC-03", "QC-04", "QC-05")), weights()),
            3.5,
            places=9,
        )


class FlatScoreTest(unittest.TestCase):
    def assertFour(
        self,
        result: object,
        adjusted: float,
        flat: float,
        adjusted_unclamped: float,
        flat_unclamped: float,
    ) -> None:
        self.assertAlmostEqual(result.adjusted_score, adjusted, places=9)
        self.assertAlmostEqual(result.flat_score, flat, places=9)
        self.assertAlmostEqual(result.adjusted_score_unclamped, adjusted_unclamped, places=9)
        self.assertAlmostEqual(result.flat_score_unclamped, flat_unclamped, places=9)
        self.assertIs(result.hard_gate_triggered, False)

    def test_fl01_all_weights_1_make_adjusted_equal_flat(self) -> None:
        self.assertFour(compute_total_score(scores({"QC-01": 3.0}), eligible(), weights()), 3.5, 3.5, 3.5, 3.5)

    def test_fl02_heavy_weight_axis_makes_flat_higher(self) -> None:
        result = compute_total_score(scores({"QC-01": 3.0}), eligible(), weights({"QC-01": 2.0}))
        self.assertFour(result, 3.0, 3.5, 3.0, 3.5)

    def test_fl03_light_weight_axis_makes_flat_lower(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0}), eligible(), weights({"QC-01": 0.5}))
        self.assertFour(result, 3.0, 2.0, 3.0, 2.0)

    def test_fl04_eligibility_also_applies_to_flat(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.0}), eligible(("QC-01",)), weights())
        self.assertFour(result, 4.0, 4.0, 4.0, 4.0)

    def test_fl05_only_adjusted_is_clamped(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.3}), eligible(), weights({"QC-01": 3.0}))
        self.assertFour(result, 0.0, 2.555, -0.335, 2.555)

    def test_fl06_only_flat_is_clamped(self) -> None:
        result = compute_total_score(scores({"QC-01": 0.1}), eligible(), weights({"QC-01": 0.1}))
        self.assertFour(result, 3.2395, 0.0, 3.2395, -3.605)

    def test_fl07_flat_exactly_zero_is_kept(self) -> None:
        result = compute_total_score(
            scores({"QC-01": 2.0, "QC-02": 2.0}), eligible(), weights({"QC-01": 0.5})
        )
        self.assertFour(result, 1.0, 0.0, 1.0, 0.0)

    def test_fl08_flat_slightly_above_zero_is_kept(self) -> None:
        result = compute_total_score(
            scores({"QC-01": 2.0, "QC-02": 2.1}), eligible(), weights({"QC-01": 0.5})
        )
        self.assertFour(result, 1.195, 0.195, 1.195, 0.195)

    def test_fl09_flat_slightly_below_zero_is_clamped(self) -> None:
        result = compute_total_score(
            scores({"QC-01": 2.0, "QC-02": 1.9}), eligible(), weights({"QC-01": 0.5})
        )
        self.assertFour(result, 0.795, 0.0, 0.795, -0.205)


class PenaltyScoreCallTest(unittest.TestCase):
    def _call(self, s: dict, e: dict, w: dict) -> tuple[object, mock.MagicMock]:
        with mock.patch.object(scoring, "penalty_score", wraps=scoring.penalty_score) as spy:
            result = compute_total_score(s, e, w)
        return result, spy

    def test_cl01_called_exactly_twice_without_hard_gate(self) -> None:
        _, spy = self._call(scores({"QC-01": 3.0}), eligible(), weights({"QC-01": 2.0}))
        self.assertEqual(spy.call_count, 2)

    def test_cl02_one_call_gets_config_weights(self) -> None:
        w = weights({"QC-01": 2.0, "QC-02": 0.5})
        s, e = scores({"QC-01": 3.0}), eligible()
        _, spy = self._call(s, e, w)
        spy.assert_has_calls([mock.call(s, e, w)], any_order=True)

    def test_cl03_other_call_gets_all_ones(self) -> None:
        s, e = scores({"QC-01": 3.0}), eligible()
        _, spy = self._call(s, e, weights({"QC-01": 2.0, "QC-02": 0.5}))
        spy.assert_has_calls([mock.call(s, e, weights())], any_order=True)

    def test_cl04_both_calls_get_same_scores_and_eligibility(self) -> None:
        s, e = scores({"QC-01": 3.0, "QC-02": 2.0}), eligible(("QC-02",))
        _, spy = self._call(s, e, weights())
        self.assertEqual(spy.call_count, 2)
        for call in spy.call_args_list:
            args = call.args + tuple(call.kwargs.values())
            self.assertEqual(args[0], s)
            self.assertEqual(args[1], e)

    def test_cl05_flat_unclamped_is_return_value_of_all_ones_call(self) -> None:
        result, _ = self._call(scores({"QC-01": 2.0}), eligible(), weights({"QC-01": 0.5}))
        self.assertAlmostEqual(result.flat_score_unclamped, 2.0, places=9)

    def test_cl06_not_called_on_hard_gate(self) -> None:
        _, spy = self._call(scores({"QC-01": 0.0}), eligible(), weights())
        self.assertEqual(spy.call_count, 0)


# --- 5-6. 10進で正確に計算する（D-62）-----------------------------------------


class DecimalExactnessTest(unittest.TestCase):
    """10進でちょうど .xx5 になる値が、float の誤差で 1 つ下に丸まらないこと。

    places=9 の比較では誤差が見えないので、== で比べ、round_for_compare の結果も確かめる。
    """

    def test_dc01_single_axis_value_is_exact(self) -> None:
        value = penalty_score(scores({"QC-01": 2.3}), eligible(), weights())
        self.assertEqual(value, 2.555)
        self.assertEqual(round_for_compare(value), 2.56)

    def test_dc02_sum_of_axes_is_exact(self) -> None:
        value = penalty_score(scores({"QC-01": 2.0, "QC-02": 2.3}), eligible(), weights())
        self.assertEqual(value, 0.555)
        self.assertEqual(round_for_compare(value), 0.56)

    def test_dc03_flat_score_is_exact(self) -> None:
        result = compute_total_score(scores({"QC-01": 2.3}), eligible(), weights({"QC-01": 3.0}))
        self.assertEqual(result.flat_score, 2.555)
        self.assertEqual(result.flat_score_unclamped, 2.555)
        self.assertEqual(round_for_compare(result.flat_score), 2.56)

    def test_dc04_negative_value_is_exact(self) -> None:
        value = penalty_score(scores({"QC-01": 0.7}), eligible(), weights())
        self.assertEqual(value, -1.445)
        self.assertEqual(round_for_compare(value), -1.45)


if __name__ == "__main__":
    unittest.main()
