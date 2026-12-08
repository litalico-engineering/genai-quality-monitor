"""劣化検知（設計 3-8）。4つの基準を独立に判定する。比較は P6 の丸めをしてから。

value は丸めずに持ち、比べるときだけ丸める。窓が空なら誤りではなく SKIPPED にする。
最小件数による判定スキップは設けない（D-5）。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .models import (
    Alert,
    AlertKind,
    CriterionResult,
    CriterionStatus,
    DailyAggregate,
    DetectionConfig,
    DetectionResult,
)
from .rounding import diff_for_compare, round_for_compare

_HUNDREDTHS = Decimal("0.01")


def check_below_floor(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """① [B] の平均 < floor。[B] の件数0ならスキップ。

    平均は合計と件数から Decimal のまま割って丸め、floor も Decimal にして比べる（D-54・D-67）。
    float の平均（agg.b.average）を経由すると、10進で 3.19499… の平均が 3.195 になって
    3.20 に丸まることがあるため。value には丸める前の float の平均を持つ。
    """
    kind, threshold = AlertKind.BELOW_FLOOR, cfg.floor
    value = agg.b.average
    if value is None:
        return _skipped(kind, threshold, "[B] の評価がありません")
    average = (Decimal(str(agg.b.score_sum)) / Decimal(agg.b.eval_count)).quantize(
        _HUNDREDTHS, rounding=ROUND_HALF_UP
    )
    fired = average < Decimal(str(threshold))
    return _judged(kind, fired, value, threshold, f"[B] の平均 {average}（floor {threshold}）")


def check_gradual_decline(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """② [B] − [D] ≤ gradual_threshold。[B] か [D] の件数0ならスキップ。"""
    kind, threshold = AlertKind.GRADUAL_DECLINE, cfg.gradual_threshold
    b, d = agg.b.average, agg.d.average
    if b is None or d is None:
        return _skipped(kind, threshold, "[B] か [D] の評価がありません")
    value = diff_for_compare(b, d)  # 差は Decimal で取る（D-32）
    fired = round_for_compare(value) <= threshold
    return _judged(kind, fired, value, threshold, f"[B] − [D] = {round_for_compare(value):.2f}（閾値 {threshold}）")


def check_sudden_drop(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """③ [A] の日次スコア − [C] ≤ sudden_threshold。[A] か [C] の件数0ならスキップ。"""
    kind, threshold = AlertKind.SUDDEN_DROP, cfg.sudden_threshold
    a, c = agg.a.daily_score, agg.c.average
    if a is None or c is None:
        return _skipped(kind, threshold, "[A] か [C] の評価がありません")
    value = diff_for_compare(a, c)  # 差は Decimal で取る（D-32）
    fired = round_for_compare(value) <= threshold
    return _judged(kind, fired, value, threshold, f"[A] − [C] = {round_for_compare(value):.2f}（閾値 {threshold}）")


def check_hard_gate_spike(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """④ [A] の即0点率（件数から Decimal で百分率）> hard_gate_rate_threshold。[A] の件数0ならスキップ。

    小数の率に 100 を掛けると誤差が入るので、件数から百分率を出して小数第2位に丸め、
    閾値も百分率にして比べる（1/29 = 3.448…% → 3.45% > 3.00%: P6・D-24）。
    """
    kind, threshold = AlertKind.HARD_GATE_SPIKE, cfg.hard_gate_rate_threshold
    value = agg.a.hard_gate_rate
    if value is None:
        return _skipped(kind, threshold, "[A] の評価がありません")
    percent = (Decimal(agg.a.hard_gate_count) * 100 / Decimal(agg.a.eval_count)).quantize(
        _HUNDREDTHS, rounding=ROUND_HALF_UP
    )
    fired = percent > Decimal(str(threshold)) * 100
    return _judged(kind, fired, value, threshold, f"[A] の即0点率 {percent}%（閾値 {threshold * 100:.2f}%）")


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


def _skipped(kind: AlertKind, threshold: float, detail: str) -> CriterionResult:
    return CriterionResult(kind=kind, status=CriterionStatus.SKIPPED, value=None, threshold=threshold, detail=detail)


def _judged(kind: AlertKind, fired: bool, value: float, threshold: float, detail: str) -> CriterionResult:
    status = CriterionStatus.FIRED if fired else CriterionStatus.NOT_FIRED
    return CriterionResult(kind=kind, status=status, value=value, threshold=threshold, detail=detail)
