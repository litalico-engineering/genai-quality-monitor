"""スコア化で受け渡すデータの型。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class QcJudgement:
    label: Any  # "OK"・"warning"・"critical" か 1〜5。読めない値も届きうる（J8）
    reason: str | None = None


@dataclass(frozen=True)
class RawJudgeResult:
    """Judge の結果1件。形は docs/notes/dev-policy-2026-12-late/test-cases.md の5節。"""

    trace_id: str
    evaluated_at_utc: datetime
    output_format: str  # スコア設定の normalization にある形式
    judge_model_id: str
    judge_prompt_version: str
    qc_results: Mapping[str, QcJudgement]


@dataclass(frozen=True)
class ProductScoringConfig:
    """1プロダクト分のスコア設定。QC の一覧は持たない。どの QC を見るかは Judge が決める。"""

    config_version: str
    normalization: Mapping[str, Mapping[str, float]]  # 形式 → ラベル（文字列）→ 0.0〜4.0
    weights: Mapping[str, float]  # 無い QC は 1.0
    excluded: frozenset[str]  # 算出対象から外す QC


@dataclass(frozen=True)
class ProductOverride:
    """1プロダクト分の上書き。書いていない項目は、共通の既定値のまま。"""

    weights: Mapping[str, float] = field(default_factory=dict)  # 書いた QC の重みだけを変える
    # 一覧ごと置き換える。足すだけだと、既定で外した QC を算出対象に戻せない
    excluded: frozenset[str] | None = None


@dataclass(frozen=True)
class ScoringConfig:
    """全プロダクト分のスコア設定。共通の既定値と、プロダクトごとの上書き。

    点の表と版は、上書きできない。点の表まで分けると、Judge の結果を読むときに使える形式が決まらない（G6）。
    """

    default: ProductScoringConfig
    overrides: Mapping[str, ProductOverride] = field(default_factory=dict)  # product_id → 上書き

    def for_product(self, product_id: str) -> ProductScoringConfig:
        """上書きの無いプロダクトは、既定値をそのまま使う。"""
        override = self.overrides.get(product_id)
        if override is None:
            return self.default
        excluded = self.default.excluded if override.excluded is None else override.excluded
        return replace(
            self.default,
            weights={**self.default.weights, **override.weights},
            excluded=excluded,
        )


@dataclass(frozen=True)
class ScoreResult:
    """unclamped は 0.0 で止める前の値。即0点なら、式を使わないので None。"""

    adjusted_score: float
    flat_score: float
    hard_gate_triggered: bool
    adjusted_score_unclamped: float | None
    flat_score_unclamped: float | None


@dataclass(frozen=True)
class ScoredJudgement:
    """1件のスコア化の成功。qc_scores と qc_eligible には、外した QC も含めて、Judge が返した全 QC を残す（J6）。"""

    trace_id: str
    config_version: str
    result: ScoreResult
    qc_scores: Mapping[str, float | None]  # None は「算出対象から外した」の意味だけ
    qc_eligible: Mapping[str, bool]


@dataclass(frozen=True)
class InvocationMeta:
    """評価の行に写す、LLM呼び出し記録の値。"""

    trace_id: str
    product_id: str
    model_id: str
    prompt_version: str | None
    date_jst: str  # 呼び出しの日（YYYY-MM-DD）。評価もこの日で数える（B15）


@dataclass(frozen=True)
class UnevaluatedInvocation:
    """評価の行がまだ無い記録。テキストは、content が無い・値が無いなら None。"""

    meta: InvocationMeta
    input_text: str | None
    output_text: str | None


@dataclass(frozen=True)
class Evaluation:
    """保存する評価1件。どの呼び出しを、どの Judge の結果で、どう採点したか。"""

    invocation: InvocationMeta
    raw: RawJudgeResult
    scored: ScoredJudgement
