"""Judge のラベルを点にする。"""

from __future__ import annotations

from .errors import ScoringError, ScoringErrorKind
from .models import ProductScoringConfig, RawJudgeResult


def normalize(
    raw: RawJudgeResult, config: ProductScoringConfig
) -> dict[str, float | None] | ScoringError:
    """全 QC の点を返す。算出対象から外した QC は、結果にあっても見ずに None にする（J6）。

    スコアにできない QC が複数あれば、設定の並びで最初の1つを返す。
    """
    # 形式ごとに表を分ける。1つにまとめると、five_level に混ざった OK を採点してしまう（J12）
    score_by_label = config.normalization[raw.output_format]
    scores: dict[str, float | None] = {}
    for qc_id, is_eligible in config.eligible.items():
        if not is_eligible:
            scores[qc_id] = None
            continue
        judgement = raw.qc_results.get(qc_id)
        if judgement is None:
            return ScoringError(ScoringErrorKind.MISSING_QC, raw.trace_id, qc_id)
        # five_level のラベルは数字で届くので、設定のキーに合わせて文字列にする
        label = str(judgement.label)
        if label not in score_by_label:
            return ScoringError(ScoringErrorKind.UNKNOWN_LABEL, raw.trace_id, qc_id)
        scores[qc_id] = score_by_label[label]
    return scores
