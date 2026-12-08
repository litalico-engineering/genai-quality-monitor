"""変換ステップ（設計 3-5）。プロダクト用 Config の合成と、モデル図の Step1〜3（①正規化・②算出対象・③重み）。"""

from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

from .errors import ScoringError, ScoringErrorKind
from .models import ProductScoringConfig, QcOverride, RawJudgeResult, ScoringConfig


def resolve_product_config(config: ScoringConfig, product_id: str) -> ProductScoringConfig:
    """既定値に、そのプロダクトの上書き（あれば）を QC 単位で重ねる。

    プロダクト名は大文字・小文字を区別する（打ち間違えた上書きは効かない: D-38 K13）。
    """
    override = config.product_overrides.get(product_id, QcOverride())
    return ProductScoringConfig(
        product_id=product_id,
        config_version=config.config_version,
        judge_output_format=config.judge_output_format,
        normalization=dict(config.normalization),
        qc_ids=config.qc_ids,
        eligible=dict(config.default_eligible) | dict(override.eligible),
        weights=dict(config.default_weights) | dict(override.weights),
    )


def normalize(
    raw: RawJudgeResult, config: ProductScoringConfig
) -> Mapping[str, float | None] | ScoringError:
    """① Judge 生評価のラベルを 0.0〜4.0 のスコアにする。Config の全 QC 分を返す。

    確かめる順は 形式 → 未定義の QC → ラベル で、最初の誤り1つを返す。QC は ID の昇順（文字列順）に見る。
    算出対象かどうかは見ない（score_one の仕事）。生評価に無い QC（キーが無い・値が null）は None にする。
    返す Mapping は読み取り専用。
    """
    if raw.output_format != config.judge_output_format:
        return _error(
            raw,
            ScoringErrorKind.FORMAT_MISMATCH,
            None,
            f"出力形式が Config と一致しません（生評価: {raw.output_format}, Config: {config.judge_output_format}）",
        )

    known = set(config.qc_ids)
    for qc_id in sorted(raw.qc_results):
        if qc_id not in known:  # 値が null でもキーがあれば対象（D-24）
            return _error(raw, ScoringErrorKind.UNKNOWN_QC, qc_id, f"{qc_id} は Config に定義がありません")

    scores: dict[str, float | None] = {qc_id: None for qc_id in config.qc_ids}
    for qc_id in sorted(raw.qc_results):
        judgement = raw.qc_results[qc_id]
        label = None if judgement is None else judgement.label
        if label is None:  # str(None) は "None" になるので、先に見る
            continue
        key = str(label)
        if key not in config.normalization:
            return _error(
                raw,
                ScoringErrorKind.UNKNOWN_LABEL,
                qc_id,
                f"{qc_id} のラベル「{key}」は正規化マッピングにありません（形式: {config.judge_output_format}）",
            )
        scores[qc_id] = config.normalization[key]
    return MappingProxyType(scores)


def decide_eligibility(config: ProductScoringConfig) -> Mapping[str, bool]:
    """② 全 QC の算出対象フラグ（読み取り専用）。"""
    return MappingProxyType({qc_id: config.eligible[qc_id] for qc_id in config.qc_ids})


def decide_weights(config: ProductScoringConfig) -> Mapping[str, float]:
    """③ 全 QC の重み（読み取り専用）。"""
    return MappingProxyType({qc_id: config.weights[qc_id] for qc_id in config.qc_ids})


def _error(raw: RawJudgeResult, kind: ScoringErrorKind, qc_id: str | None, detail: str) -> ScoringError:
    return ScoringError(kind=kind, trace_id=raw.trace_id, qc_id=qc_id, detail=detail)
