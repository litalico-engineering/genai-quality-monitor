"""Judge のラベルを点にする。"""

from __future__ import annotations

from .errors import ScoringError, ScoringErrorKind, ScoringProblem
from .models import ProductScoringConfig, RawJudgeResult


def normalize(
    raw: RawJudgeResult, config: ProductScoringConfig
) -> dict[str, float | None] | ScoringError:
    """Judge が返した全 QC の点を返す。算出対象から外した QC は、ラベルを見ずに None にする（J6）。

    スコアにできない QC があれば、全部の QC を見てから、結果の並びでまとめて返す（J17）。
    """
    # 形式ごとに表を分ける。1つにまとめると、five_level に混ざった OK を採点してしまう（J12）
    score_by_label = config.normalization[raw.output_format]
    scores: dict[str, float | None] = {}
    problems: list[ScoringProblem] = []
    for qc_id, judgement in raw.qc_results.items():
        if qc_id in config.excluded:
            scores[qc_id] = None
            continue
        # five_level のラベルは数字で届くので、設定のキーに合わせて文字列にする
        label = str(judgement.label)
        if label not in score_by_label:
            problems.append(ScoringProblem(ScoringErrorKind.UNKNOWN_LABEL, qc_id))
            continue
        scores[qc_id] = score_by_label[label]
    # 減点も即0点も起きず、4.0 点になるため（J16）
    if not problems and all(score is None for score in scores.values()):
        problems.append(ScoringProblem(ScoringErrorKind.NO_ELIGIBLE_QC, None))
    if problems:
        return ScoringError(raw.trace_id, tuple(problems))
    return scores
