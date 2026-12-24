"""保存済みの LLM呼び出し記録を、Judge の結果で評価して保存する。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from ..adapters.sqlite.evaluations import list_unevaluated, save_evaluations
from ..core.models import Evaluation, ProductScoringConfig, RawJudgeResult
from ..core.scoring import score_one


@dataclass(frozen=True)
class EvaluateResult:
    evaluated: int


def evaluate(
    conn: sqlite3.Connection,
    judge_results: Mapping[str, RawJudgeResult],
    config: ProductScoringConfig,
) -> EvaluateResult:
    """今回届いた分ではなく、評価の行がまだ無い記録を評価する。途中で止まっても、次の実行で拾える（P4）。"""
    evaluations: list[Evaluation] = []
    for invocation in list_unevaluated(conn):
        raw = judge_results[invocation.trace_id]
        evaluations.append(Evaluation(invocation, raw, score_one(raw, config)))
    # 全件のスコア化が終わってから、1回で書く
    save_evaluations(conn, evaluations)
    return EvaluateResult(evaluated=len(evaluations))
