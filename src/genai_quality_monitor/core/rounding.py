"""閾値と比べる前の丸め（設計 3-2 P6・3-12）。

前提「有限の数」は、スコアがマッピングの値からしか作られず、マッピングの nan・inf を
Config の検証で弾く（D-47）ので保証される。関数の中では確かめない（D-48）。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_HUNDREDTHS = Decimal("0.01")


def round_for_compare(x: float) -> float:
    """小数第3位を四捨五入（ROUND_HALF_UP）して小数第2位にする。

    Python の round() は偶数丸めで 2.675 が 2.67 になるので使わない。負の数は 0 から遠い側へ丸める。
    丸めた結果が 0 なら 0.0 を返す（−0.0 だとレポートで -0.00 と表示されるため）。
    """
    rounded = float(Decimal(str(x)).quantize(_HUNDREDTHS, rounding=ROUND_HALF_UP))
    return rounded if rounded != 0.0 else 0.0
