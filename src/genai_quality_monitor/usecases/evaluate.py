"""保存済みの LLM呼び出し記録を、Judge の結果で評価して保存する。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from ..adapters.sqlite.evaluations import list_unevaluated, save_evaluations
from ..core.errors import ScoringError, ScoringErrorKind, ScoringProblem
from ..core.models import Evaluation, RawJudgeResult, ScoringConfig
from ..core.scoring import score_one


@dataclass(frozen=True)
class EvaluateResult:
    """評価の行がまだ無かった記録は、3つのうち1つにだけ入る。"""

    evaluated: int
    incomplete: int  # 入力と出力がそろわない件（R4）。エラーではない
    errors: list[ScoringError]  # スコアにできなかった件。直すまで次の実行でも出る


def evaluate(
    conn: sqlite3.Connection,
    judge_results: Mapping[str, RawJudgeResult],
    config: ScoringConfig,
) -> EvaluateResult:
    """今回届いた分ではなく、評価の行がまだ無い記録を評価する。途中で止まっても、次の実行で拾える（P4）。"""
    evaluations: list[Evaluation] = []
    errors: list[ScoringError] = []
    incomplete = 0
    for unevaluated in list_unevaluated(conn):
        # Judge の結果を引く前に判定する。後にすると、結果が無いエラー（J9）に数えてしまう
        if not (unevaluated.input_text and unevaluated.output_text):
            incomplete += 1
            continue
        invocation = unevaluated.meta
        raw = judge_results.get(invocation.trace_id)
        if raw is None:
            problem = ScoringProblem(ScoringErrorKind.MISSING_JUDGE_RESULT, None)
            errors.append(ScoringError(invocation.trace_id, (problem,)))
            continue
        outcome = score_one(raw, config.for_product(invocation.product_id))
        if isinstance(outcome, ScoringError):
            errors.append(outcome)
        else:
            evaluations.append(Evaluation(invocation, raw, outcome))
    # 全件のスコア化が終わってから、1回で書く
    save_evaluations(conn, evaluations)
    return EvaluateResult(evaluated=len(evaluations), incomplete=incomplete, errors=errors)
