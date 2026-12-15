"""round_for_compare の単体テスト。

ケースは RC（即0点の判定で 0.0 と比べる前の丸め。設計 3-2 P6）。
丸めの結果は assertEqual で比べる（10進で割り切れる値として一致するはず: D-32）。
"""

from __future__ import annotations

import math
import unittest

from genai_quality_monitor.core.rounding import round_for_compare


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


if __name__ == "__main__":
    unittest.main()
