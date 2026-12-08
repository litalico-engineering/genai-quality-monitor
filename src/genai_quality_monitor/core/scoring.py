"""総合品質スコア化（設計 3-6）。モデル図の ④ハードゲート・⑤減点合算と、1件スコア化の入口。

前提「算出対象の QC が1つ以上あり、そのスコアがすべてある」は score_one が保証する（NO_ELIGIBLE_QC・
MISSING_QC）。「スコア・重みが有限の数」は Config の検証が保証する（D-47）。is_hard_gate・penalty_score・
compute_total_score は前提を確かめない（D-48）。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Mapping

from .conversion import decide_eligibility, decide_weights, normalize
from .errors import CoreInputError, CoreInputErrorCode, ScoringError, ScoringErrorKind
from .models import ProductScoringConfig, RawJudgeResult, ScoredJudgement, ScoreResult
from .rounding import round_for_compare

ScoreOutcome = ScoredJudgement | ScoringError

MAX_SCORE = Decimal("4.0")
_HALF = Decimal("0.5")


def is_hard_gate(scores: Mapping[str, float], eligible: Mapping[str, bool]) -> bool:
    """④ 算出対象の QC に 0.0 があるか（P6 の丸めをしてから比べる）。算出対象外の 0.0 は見ない。"""
    return any(round_for_compare(scores[qc_id]) == 0.0 for qc_id, on in eligible.items() if on)


def penalty_score(
    scores: Mapping[str, float], eligible: Mapping[str, bool], weights: Mapping[str, float]
) -> float:
    """⑤ 4.0 - 0.5 × Σ{重み × (4.0 - スコア)^2} を算出対象の QC だけで計算する。下限で止めない。

    スコア・重みを Decimal(str(値)) にしてから計算し、最後に float に戻す（D-62）。float のまま計算すると、
    10進でちょうど 2.555 になる値が 2.5549999999999997 になり、P6 の丸めで 2.55 になってしまうため。
    入力が小数第1位までなので、Decimal の計算は誤差なく済む（足す順番にもよらない）。
    """
    penalty = sum(
        (
            Decimal(str(weights[qc_id])) * (MAX_SCORE - Decimal(str(scores[qc_id]))) ** 2
            for qc_id, on in eligible.items()
            if on
        ),
        Decimal(0),
    )
    return float(MAX_SCORE - _HALF * penalty)


def compute_total_score(
    scores: Mapping[str, float], eligible: Mapping[str, bool], weights: Mapping[str, float]
) -> ScoreResult:
    """即0点の判定と減点合算をまとめ、調整後スコアとフラットスコアを出す。

    フラットスコアは、同じ penalty_score を重みを全部 1.0 にして呼んだもの（式を1か所にする）。
    penalty_score はモジュールの名前で引く（テストで呼び出しを確かめるため: CL）。
    """
    if is_hard_gate(scores, eligible):
        return ScoreResult(
            adjusted_score=0.0,
            flat_score=0.0,
            hard_gate_triggered=True,
            adjusted_score_unclamped=None,
            flat_score_unclamped=None,
        )
    adjusted = penalty_score(scores, eligible, weights)
    flat = penalty_score(scores, eligible, {qc_id: 1.0 for qc_id in weights})
    return ScoreResult(
        adjusted_score=max(0.0, adjusted),
        flat_score=max(0.0, flat),
        hard_gate_triggered=False,
        adjusted_score_unclamped=adjusted,
        flat_score_unclamped=flat,
    )


def score_one(raw: RawJudgeResult, config: ProductScoringConfig) -> ScoreOutcome:
    """変換ステップ → 総合品質スコア化を順に呼ぶ。1件の失敗は ScoringError を返す。

    違うプロダクトの Config を渡すのは呼び出し側の誤りなので、例外にする（P5）。
    """
    if raw.product_id != config.product_id:
        raise CoreInputError(
            CoreInputErrorCode.PRODUCT_MISMATCH,
            expected=config.product_id,
            actual=raw.product_id,
            message=f"product_id が Config と一致しません（生評価: {raw.product_id}, Config: {config.product_id}）",
        )

    normalized = normalize(raw, config)
    if isinstance(normalized, ScoringError):
        return normalized
    eligible = decide_eligibility(config)
    weights = decide_weights(config)

    targets = sorted(qc_id for qc_id, on in eligible.items() if on)
    if not targets:
        return ScoringError(
            kind=ScoringErrorKind.NO_ELIGIBLE_QC,
            trace_id=raw.trace_id,
            qc_id=None,
            detail=f"算出対象の QC がありません（product_id: {config.product_id}）",
        )
    for qc_id in targets:
        if normalized[qc_id] is None:
            return ScoringError(
                kind=ScoringErrorKind.MISSING_QC,
                trace_id=raw.trace_id,
                qc_id=qc_id,
                detail=(
                    f"{qc_id} は算出対象ですが、生評価にありません（Judge の出力が欠けていないか、"
                    "プロダクトの上書きで算出対象外にし忘れていないかを確認してください）"
                ),
            )

    # 算出対象外の QC は None でもよい（スコアに使わない）。計算には算出対象の分だけを渡す。
    scores = {qc_id: normalized[qc_id] for qc_id in targets}
    result = compute_total_score(
        scores,
        {qc_id: True for qc_id in targets},
        {qc_id: weights[qc_id] for qc_id in targets},
    )
    return ScoredJudgement(
        trace_id=raw.trace_id,
        product_id=config.product_id,
        config_version=config.config_version,
        result=result,
        qc_scores=dict(normalized),
        qc_eligible=dict(eligible),
    )
