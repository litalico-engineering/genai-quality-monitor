"""QC ごとの点から、1件のスコアを計算する。"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from .conversion import normalize
from .errors import ScoringError
from .models import ProductScoringConfig, RawJudgeResult, ScoredJudgement, ScoreResult

MAX_SCORE = Decimal("4.0")
PENALTY_FACTOR = Decimal("0.5")


def is_hard_gate(scores: Mapping[str, float]) -> bool:
    """0.0 の QC が1つでもあれば、即0点にする。"""
    return any(score == 0.0 for score in scores.values())


def penalty_score(scores: Mapping[str, float], weights: Mapping[str, float]) -> float:
    """4.0 − 0.5 ×（重み ×（4.0 − 点）² の合計）。0.0 を下回っても止めない。重みの無い QC は 1.0。

    float のまま計算すると、10進でちょうどの値がわずかにずれるので、Decimal で計算する。
    """
    penalty = sum(
        (
            Decimal(str(weights.get(qc_id, 1.0))) * (MAX_SCORE - Decimal(str(score))) ** 2
            for qc_id, score in scores.items()
        ),
        Decimal(0),
    )
    return float(MAX_SCORE - PENALTY_FACTOR * penalty)


def compute_total_score(
    scores: Mapping[str, float], weights: Mapping[str, float]
) -> ScoreResult:
    """算出対象の QC の点だけを受け取る。フラットスコアは、重みを全部 1.0 にした調整後スコア。"""
    if is_hard_gate(scores):
        return ScoreResult(
            adjusted_score=0.0,
            flat_score=0.0,
            hard_gate_triggered=True,
            adjusted_score_unclamped=None,
            flat_score_unclamped=None,
        )
    adjusted = penalty_score(scores, weights)
    flat = penalty_score(scores, {})
    return ScoreResult(
        adjusted_score=max(0.0, adjusted),
        flat_score=max(0.0, flat),
        hard_gate_triggered=False,
        adjusted_score_unclamped=adjusted,
        flat_score_unclamped=flat,
    )


def score_one(
    raw: RawJudgeResult, config: ProductScoringConfig
) -> ScoredJudgement | ScoringError:
    """Judge の結果1件をスコアにする。スコアにできなければ ScoringError を返す。"""
    qc_scores = normalize(raw, config)
    if isinstance(qc_scores, ScoringError):
        return qc_scores
    eligible_scores = {
        qc_id: score for qc_id, score in qc_scores.items() if score is not None
    }
    return ScoredJudgement(
        trace_id=raw.trace_id,
        config_version=config.config_version,
        result=compute_total_score(eligible_scores, config.weights),
        qc_scores=qc_scores,
        qc_eligible={qc_id: qc_id not in config.excluded for qc_id in qc_scores},
    )
