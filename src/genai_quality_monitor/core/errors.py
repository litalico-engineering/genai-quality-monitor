"""スコア化のエラーの型。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ScoringErrorKind(StrEnum):
    MISSING_QC = "missing_qc"  # 算出対象の QC が、Judge の結果に無い（J7）
    UNKNOWN_LABEL = "unknown_label"  # ラベルを点にできない（J8・J12）
    MISSING_JUDGE_RESULT = "missing_judge_result"  # Judge の結果そのものが無い（J9）


@dataclass(frozen=True)
class ScoringError:
    """1件のスコア化の失敗。1件の失敗で全体を止めないよう、例外にせず値で返す。"""

    kind: ScoringErrorKind
    trace_id: str
    qc_id: str | None  # Judge の結果そのものが無いときは None
