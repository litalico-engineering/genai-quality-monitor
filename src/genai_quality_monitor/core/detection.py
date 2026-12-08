"""劣化検知（設計 3-8）。4つの基準を独立に判定する。比較は P6 の丸めをしてから。

value は丸めずに持ち、比べるときだけ丸める。窓が空なら誤りではなく SKIPPED にする。
最小件数による判定スキップは設けない（D-5）。
"""

from __future__ import annotations

from decimal import Decimal

from .models import (
    Alert,
    AlertKind,
    CriterionResult,
    CriterionStatus,
    DailyAggregate,
    DetectionConfig,
    DetectionResult,
)
from .rounding import decimal_mean as _mean
from .rounding import decimal_percent
from .rounding import round_decimal_for_compare as _round


def check_below_floor(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """① [B] の平均 < floor。[B] の件数0ならスキップ。

    平均は合計と件数から Decimal のまま割って丸め、floor も Decimal にして比べる（D-54・D-67）。
    float の平均（agg.b.average）を経由すると、10進で 3.19499… の平均が 3.195 になって
    3.20 に丸まることがあるため。value には丸める前の float の平均を持つ。
    """
    kind, threshold = AlertKind.BELOW_FLOOR, cfg.floor
    value = agg.b.average
    if value is None:
        return _skipped(kind, threshold, _round(_decimal(threshold)), "[B] の評価がありません")
    average = _round(_mean(agg.b.score_sum, agg.b.eval_count))
    compared_threshold = _round(_decimal(threshold))
    fired = average < compared_threshold
    return _judged(kind, fired, value, threshold, average, compared_threshold, f"[B] の平均 {average}（floor {threshold}）")


def check_gradual_decline(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """② [B] − [D] ≤ gradual_threshold。[B] か [D] の件数0ならスキップ。

    2つの平均を合計と件数から Decimal のまま出して引き、丸めて比べる（D-32・D-67）。
    """
    kind, threshold = AlertKind.GRADUAL_DECLINE, cfg.gradual_threshold
    b, d = agg.b, agg.d
    if b.eval_count == 0 or d.eval_count == 0:
        return _skipped(kind, threshold, _round(_decimal(threshold)), "[B] か [D] の評価がありません")
    diff = _mean(b.score_sum, b.eval_count) - _mean(d.score_sum, d.eval_count)
    rounded = _round(diff)
    compared_threshold = _round(_decimal(threshold))
    fired = rounded <= compared_threshold
    return _judged(
        kind, fired, float(diff), threshold, rounded, compared_threshold, f"[B] − [D] = {rounded}（閾値 {threshold}）"
    )


def check_sudden_drop(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """③ [A] の日次スコア − [C] ≤ sudden_threshold。[A] か [C] の件数0ならスキップ。

    ②と同じく、日次スコアと [C] の平均を Decimal のまま出して引き、丸めて比べる（D-32・D-67）。
    """
    kind, threshold = AlertKind.SUDDEN_DROP, cfg.sudden_threshold
    a, c = agg.a, agg.c
    if a.eval_count == 0 or c.eval_count == 0:
        return _skipped(kind, threshold, _round(_decimal(threshold)), "[A] か [C] の評価がありません")
    diff = _mean(a.score_sum, a.eval_count) - _mean(c.score_sum, c.eval_count)
    rounded = _round(diff)
    compared_threshold = _round(_decimal(threshold))
    fired = rounded <= compared_threshold
    return _judged(
        kind, fired, float(diff), threshold, rounded, compared_threshold, f"[A] − [C] = {rounded}（閾値 {threshold}）"
    )


def check_hard_gate_spike(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """④ [A] の即0点率（件数から Decimal で百分率）> hard_gate_rate_threshold。[A] の件数0ならスキップ。

    小数の率に 100 を掛けると誤差が入るので、件数から百分率を出して小数第2位に丸め、
    閾値も百分率にして比べる（1/29 = 3.448…% → 3.45% > 3.00%: P6・D-24）。
    """
    kind, threshold = AlertKind.HARD_GATE_SPIKE, cfg.hard_gate_rate_threshold
    compared_threshold = _round(_decimal(threshold) * 100)
    value = agg.a.hard_gate_rate
    if value is None:
        return _skipped(kind, threshold, compared_threshold, "[A] の評価がありません")
    percent = _round(decimal_percent(agg.a.hard_gate_count, agg.a.eval_count))
    fired = percent > compared_threshold
    return _judged(
        kind, fired, value, threshold, percent, compared_threshold,
        f"[A] の即0点率 {percent}%（閾値 {threshold * 100:.2f}%）",
    )


def detect(agg: DailyAggregate, cfg: DetectionConfig) -> DetectionResult:
    """①〜④を必ず全部呼び、FIRED のものだけ Alert にする。"""
    criteria = (
        check_below_floor(agg, cfg),
        check_gradual_decline(agg, cfg),
        check_sudden_drop(agg, cfg),
        check_hard_gate_spike(agg, cfg),
    )
    alerts = tuple(
        Alert(
            kind=c.kind,
            target_date=agg.base_date,
            value=c.value,
            threshold=c.threshold,
            product_id=agg.product_id,
            message=c.detail,
        )
        for c in criteria
        if c.status is CriterionStatus.FIRED and c.value is not None
    )
    return DetectionResult(product_id=agg.product_id, base_date=agg.base_date, criteria=criteria, alerts=alerts)


def _decimal(x: float) -> Decimal:
    """float を、str() で表した10進の値の Decimal にする（Decimal(x) だと2進の誤差まで写すため）。"""
    return Decimal(str(x))


def _skipped(kind: AlertKind, threshold: float, compared_threshold: Decimal, detail: str) -> CriterionResult:
    return CriterionResult(
        kind=kind, status=CriterionStatus.SKIPPED, value=None, threshold=threshold,
        compared_threshold=compared_threshold, detail=detail,
    )


def _judged(
    kind: AlertKind,
    fired: bool,
    value: float,
    threshold: float,
    compared_value: Decimal,
    compared_threshold: Decimal,
    detail: str,
) -> CriterionResult:
    """value・threshold は丸める前、compared_value・compared_threshold は実際に比べた値（D-72）。"""
    status = CriterionStatus.FIRED if fired else CriterionStatus.NOT_FIRED
    return CriterionResult(
        kind=kind, status=status, value=value, threshold=threshold,
        compared_threshold=compared_threshold, detail=detail, compared_value=compared_value,
    )
