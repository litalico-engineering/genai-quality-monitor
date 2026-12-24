"""スコア化のエラーの型。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ScoringErrorKind(StrEnum):
    NO_ELIGIBLE_QC = "no_eligible_qc"  # 算出対象の QC が1つも無い（J16）
    UNKNOWN_LABEL = "unknown_label"  # ラベルを点にできない（J8・J12）
    MISSING_JUDGE_RESULT = "missing_judge_result"  # Judge の結果そのものが無い（J9）


@dataclass(frozen=True)
class ScoringProblem:
    kind: ScoringErrorKind
    qc_id: str | None  # どの QC の問題でもないときは None


@dataclass(frozen=True)
class ScoringError:
    """1件のスコア化の失敗。1件の失敗で全体を止めないよう、例外にせず値で返す。"""

    trace_id: str
    problems: tuple[ScoringProblem, ...]  # 1つ以上。直す箇所が一度で分かるよう、全部入れる（J17）
