"""round_for_compare・diff_for_compare の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の 5-1（RC）・5-1b（DF）。
丸めの結果と差は assertEqual で比べる（10進で割り切れる値として一致するはず: D-32）。
"""

from __future__ import annotations

import math
import unittest

from genai_quality_monitor.core.rounding import diff_for_compare, round_for_compare


class RoundForCompareTest(unittest.TestCase):
    def test_rc01_third_decimal_below_5_rounds_down(self) -> None:
        self.assertEqual(round_for_compare(1.234), 1.23)

    def test_rc02_third_decimal_5_rounds_up_not_to_even(self) -> None:
        # Python の round(2.675, 2) は 2.67 になる
        self.assertEqual(round_for_compare(2.675), 2.68)

    def test_rc03_negative_xx5_rounds_away_from_zero(self) -> None:
        self.assertEqual(round_for_compare(-0.295), -0.30)

    def test_rc04_negative_xx4_rounds_toward_zero(self) -> None:
        self.assertEqual(round_for_compare(-0.294), -0.29)

    def test_rc05_float_error_of_3_5_minus_3_8_becomes_minus_0_3(self) -> None:
        self.assertEqual(round_for_compare(-0.2999999999999998), -0.30)

    def test_rc06_0_004_becomes_0_00(self) -> None:
        self.assertEqual(round_for_compare(0.004), 0.00)

    def test_rc07_0_005_becomes_0_01(self) -> None:
        self.assertEqual(round_for_compare(0.005), 0.01)

    def test_rc08_negative_value_rounding_to_zero_returns_positive_zero(self) -> None:
        result = round_for_compare(-0.004)
        self.assertEqual(math.copysign(1.0, result), 1.0)
        self.assertEqual(f"{result:.2f}", "0.00")

    def test_rc09_int_input_returns_float(self) -> None:
        result = round_for_compare(4)
        self.assertIsInstance(result, float)
        self.assertEqual(result, 4.0)

    def test_rc10_value_with_float_error_is_rounded_as_is(self) -> None:
        # (3.0 + 3.03) / 2 は 3.0149999999999997。誤差を取り除くのは呼び出し側
        self.assertEqual(round_for_compare(3.0149999999999997), 3.01)

    def test_rc11_matches_integer_half_up_over_score_range(self) -> None:
        for k in range(-4000, 4001):
            sign = -1 if k < 0 else 1
            expected = sign * ((abs(k) + 5) // 10) / 100 + 0.0
            with self.subTest(k=k):
                self.assertEqual(round_for_compare(k / 1000), expected)


class DiffForCompareTest(unittest.TestCase):
    def test_df01_diff_is_new_minus_base(self) -> None:
        self.assertEqual(diff_for_compare(3.0, 3.5), -0.5)

    def test_df02_decimal_diff_is_minus_0_295_where_float_gives_0_29499(self) -> None:
        diff = diff_for_compare(3.205, 3.5)
        self.assertEqual(diff, -0.295)
        self.assertEqual(round_for_compare(diff), -0.30)

    def test_df03_same_minus_0_295_for_pair_where_float_gives_0_29500(self) -> None:
        self.assertEqual(diff_for_compare(3.01, 3.305), -0.295)

    def test_df04_no_float_error_for_3_5_minus_3_8(self) -> None:
        self.assertEqual(diff_for_compare(3.5, 3.8), -0.3)

    def test_df05_positive_diff_has_no_float_error(self) -> None:
        self.assertEqual(diff_for_compare(3.6, 3.5), 0.1)

    def test_df06_same_values_give_zero(self) -> None:
        self.assertEqual(diff_for_compare(3.5, 3.5), 0.0)

    def test_df07_int_inputs_return_float(self) -> None:
        result = diff_for_compare(4, 3)
        self.assertIsInstance(result, float)
        self.assertEqual(result, 1.0)

    def test_df08_matches_decimal_difference_over_score_range(self) -> None:
        # 期待値は Decimal を使わず整数で出す（実装と同じ方法だと同じ誤りを見逃すため）
        mismatches = [
            (a, b)
            for a in range(0, 4001, 5)
            for b in range(0, 4001, 5)
            if diff_for_compare(a / 1000, b / 1000) != (a - b) / 1000
        ]
        self.assertEqual(mismatches, [])


if __name__ == "__main__":
    unittest.main()
