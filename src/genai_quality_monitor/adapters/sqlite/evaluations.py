"""評価の行がまだ無い記録を選び、評価を SQLite に保存する。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from typing import Any

from ...core.models import Evaluation, InvocationMeta, UnevaluatedInvocation


def list_unevaluated(conn: sqlite3.Connection) -> list[UnevaluatedInvocation]:
    """評価の行がまだ無い LLM呼び出し記録と、その入出力テキスト。"""
    return [
        UnevaluatedInvocation(InvocationMeta(*meta), input_text, output_text)
        for *meta, input_text, output_text in conn.execute(
            """
            SELECT i.trace_id, i.product_id, i.model_id, i.prompt_version, i.date_jst,
                   c.input_text, c.output_text
            FROM llm_invocations AS i
            LEFT JOIN contents AS c ON c.trace_id = i.content_ref
            LEFT JOIN evaluations AS e ON e.trace_id = i.trace_id
            WHERE e.trace_id IS NULL
            ORDER BY i.trace_id
            """
        )
    ]


def save_evaluations(conn: sqlite3.Connection, evaluations: Iterable[Evaluation]) -> None:
    """まとめて1回で書く。途中で例外になれば、1行も残さない。同じ trace_id の行があれば書かない。"""
    rows = [_to_row(evaluation) for evaluation in evaluations]
    if not rows:
        return
    columns = ", ".join(rows[0])
    values = ", ".join(f":{column}" for column in rows[0])
    with conn:
        conn.executemany(
            f"INSERT INTO evaluations ({columns}) VALUES ({values}) ON CONFLICT (trace_id) DO NOTHING",
            rows,
        )


def _to_row(evaluation: Evaluation) -> dict[str, Any]:
    invocation, raw, scored = evaluation.invocation, evaluation.raw, evaluation.scored
    # 別の呼び出しの点が付いた行は、後から見ても誤りと分からないので、書く前に弾く（P12）
    if not invocation.trace_id == raw.trace_id == scored.trace_id:
        raise ValueError(
            "呼び出し・Judge の結果・採点の trace_id が一致しません: "
            f"{invocation.trace_id}, {raw.trace_id}, {scored.trace_id}"
        )
    # 欠けた QC は、算出対象から外した QC（値が null）と見分けられなくなるので、書く前に弾く（P6）
    if not raw.qc_results.keys() == scored.qc_scores.keys() == scored.qc_eligible.keys():
        raise ValueError(
            f"qc_results・qc_scores・qc_eligible の QC が一致しません: {invocation.trace_id}"
        )
    result = scored.result
    return {
        "trace_id": invocation.trace_id,
        "product_id": invocation.product_id,
        "date_jst": invocation.date_jst,
        "adjusted_score": result.adjusted_score,
        "flat_score": result.flat_score,
        "hard_gate_triggered": result.hard_gate_triggered,
        "adjusted_score_unclamped": result.adjusted_score_unclamped,
        "flat_score_unclamped": result.flat_score_unclamped,
        "model_id": invocation.model_id,
        "prompt_version": invocation.prompt_version,
        "judge_model_id": raw.judge_model_id,
        "judge_prompt_version": raw.judge_prompt_version,
        "config_version": scored.config_version,
        # 算出対象から外した QC も、Judge が返していれば残す
        "qc_labels": _to_json({qc_id: j.label for qc_id, j in raw.qc_results.items()}),
        "qc_reasons": _to_json({qc_id: j.reason for qc_id, j in raw.qc_results.items()}),
        "qc_scores": _to_json(scored.qc_scores),
        "qc_eligible": _to_json(scored.qc_eligible),
        "evaluated_at_utc": raw.evaluated_at_utc.isoformat(),
    }


def _to_json(by_qc: Mapping[str, Any]) -> str:
    return json.dumps(dict(by_qc), ensure_ascii=False)
