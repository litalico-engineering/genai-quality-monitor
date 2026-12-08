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
    average = _round(_mean(agg.b.score_sum, agg.b.eval_count))
    fired = average < _decimal(threshold)
    return _judged(kind, fired, value, threshold, f"[B] の平均 {average}（floor {threshold}）")


def check_gradual_decline(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """② [B] − [D] ≤ gradual_threshold。[B] か [D] の件数0ならスキップ。

    2つの平均を合計と件数から Decimal のまま出して引き、丸めて比べる（D-32・D-67）。
    """
    kind, threshold = AlertKind.GRADUAL_DECLINE, cfg.gradual_threshold
    b, d = agg.b, agg.d
    if b.eval_count == 0 or d.eval_count == 0:
        return _skipped(kind, threshold, "[B] か [D] の評価がありません")
    diff = _mean(b.score_sum, b.eval_count) - _mean(d.score_sum, d.eval_count)
    rounded = _round(diff)
    fired = rounded <= _decimal(threshold)
    return _judged(kind, fired, float(diff), threshold, f"[B] − [D] = {rounded}（閾値 {threshold}）")


def check_sudden_drop(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """③ [A] の日次スコア − [C] ≤ sudden_threshold。[A] か [C] の件数0ならスキップ。

    ②と同じく、日次スコアと [C] の平均を Decimal のまま出して引き、丸めて比べる（D-32・D-67）。
    """
    kind, threshold = AlertKind.SUDDEN_DROP, cfg.sudden_threshold
    a, c = agg.a, agg.c
    if a.eval_count == 0 or c.eval_count == 0:
        return _skipped(kind, threshold, "[A] か [C] の評価がありません")
    diff = _mean(a.score_sum, a.eval_count) - _mean(c.score_sum, c.eval_count)
    rounded = _round(diff)
    fired = rounded <= _decimal(threshold)
    return _judged(kind, fired, float(diff), threshold, f"[A] − [C] = {rounded}（閾値 {threshold}）")


def check_hard_gate_spike(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult:
    """④ [A] の即0点率（件数から Decimal で百分率）> hard_gate_rate_threshold。[A] の件数0ならスキップ。

    小数の率に 100 を掛けると誤差が入るので、件数から百分率を出して小数第2位に丸め、
    閾値も百分率にして比べる（1/29 = 3.448…% → 3.45% > 3.00%: P6・D-24）。
    """
    kind, threshold = AlertKind.HARD_GATE_SPIKE, cfg.hard_gate_rate_threshold
    value = agg.a.hard_gate_rate
    if value is None:
        return _skipped(kind, threshold, "[A] の評価がありません")
    percent = _round(Decimal(agg.a.hard_gate_count) * 100 / Decimal(agg.a.eval_count))
    fired = percent > _decimal(threshold) * 100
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


def _decimal(x: float) -> Decimal:
    """float を、str() で表した10進の値の Decimal にする（Decimal(x) だと2進の誤差まで写すため）。"""
    return Decimal(str(x))


def _mean(total: float, count: int) -> Decimal:
    """合計 ÷ 件数を Decimal のまま出す（float に戻さない: D-54・D-67）。count ≥ 1 は呼び出し元が保証する。"""
    return _decimal(total) / Decimal(count)


def _round(x: Decimal) -> Decimal:
    """小数第3位を四捨五入（ROUND_HALF_UP）して小数第2位にする（P6。round_for_compare の Decimal 版）。

    丸めた結果が 0 なら符号を落とす（−0.00 と表示しないため。round_for_compare と同じ）。
    """
    rounded = x.quantize(_HUNDREDTHS, rounding=ROUND_HALF_UP)
    return rounded if rounded != 0 else Decimal("0.00")


def _skipped(kind: AlertKind, threshold: float, detail: str) -> CriterionResult:
    return CriterionResult(kind=kind, status=CriterionStatus.SKIPPED, value=None, threshold=threshold, detail=detail)


def _judged(kind: AlertKind, fired: bool, value: float, threshold: float, detail: str) -> CriterionResult:
    status = CriterionStatus.FIRED if fired else CriterionStatus.NOT_FIRED
    return CriterionResult(kind=kind, status=status, value=value, threshold=threshold, detail=detail)
