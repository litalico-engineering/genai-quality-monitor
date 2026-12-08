"""閾値と比べる前の丸めと差の取り方（設計 3-2 P6・3-12、D-32）。

前提「有限の数」は、スコアがマッピングの値からしか作られず、マッピング・閾値の nan・inf を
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


def round_decimal_for_compare(x: Decimal) -> Decimal:
    """round_for_compare の Decimal 版。Decimal のまま出した平均や差を、float に戻さずに丸める（D-67）。

    丸めた結果が 0 なら符号を落とす（−0.00 と表示しないため。round_for_compare と同じ）。
    """
    rounded = x.quantize(_HUNDREDTHS, rounding=ROUND_HALF_UP)
    return rounded if rounded != 0 else Decimal("0.00")


def diff_for_compare(new: float, base: float) -> float:
    """新 − 基準 を 10進（Decimal）で取り、float に戻す。

    float で引くと 10進でちょうど −0.295 の差が組み合わせしだいで −0.29499… にも −0.29500… にもなり、
    丸めた結果がぶれるため。
    """
    return float(Decimal(str(new)) - Decimal(str(base)))


def decimal_mean(total: float, count: int) -> Decimal:
    """合計 ÷ 件数を Decimal のまま返す（丸めない。float に戻さない: D-54・D-67）。

    検知の①〜③とレポートの日別推移が同じ式を使う（D-72）。count ≥ 1 は呼び出し側が保証する（D-48）。
    """
    return Decimal(str(total)) / Decimal(count)


def decimal_percent(part: int, whole: int) -> Decimal:
    """件数から百分率を Decimal のまま返す（丸めない）。小数の率に 100 を掛けない（D-24）。

    検知の④とレポートの率が同じ式を使う（D-72）。whole ≥ 1 は呼び出し側が保証する（D-48）。
    """
    return Decimal(part) * 100 / Decimal(whole)
