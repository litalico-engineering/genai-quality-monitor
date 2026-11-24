"""Judge 生評価（暫定スキーマ judge-result-v0）の payload を RawJudgeResult に変換する。"""

from __future__ import annotations

from typing import Any, Mapping

from .models import QcJudgement, RawJudgeResult
from .timeutil import parse_utc

OUTPUT_FORMATS = ("ternary", "five_level")


def parse_judge_result(payload: Mapping[str, Any]) -> RawJudgeResult:
    try:
        output_format = payload["output_format"]
        if output_format not in OUTPUT_FORMATS:
            raise ValueError(f"未知の output_format: {output_format!r}")
        qc_results_raw = payload["qc_results"]
        if not isinstance(qc_results_raw, Mapping) or not qc_results_raw:
            raise ValueError("qc_results は空でないオブジェクトである必要があります")
        qc_results = {
            qc_id: QcJudgement(label=v["label"], reason=v.get("reason"))
            for qc_id, v in qc_results_raw.items()
        }
        judge = payload.get("judge") or {}
        return RawJudgeResult(
            trace_id=payload["trace_id"],
            product_id=payload["product_id"],
            message_id=payload.get("message_id"),
            output_format=output_format,
            qc_results=qc_results,
            evaluated_at_utc=parse_utc(payload["evaluated_at"]),
            judge_model_id=judge.get("model_id"),
            judge_prompt_version=judge.get("prompt_version"),
        )
    except KeyError as e:
        raise ValueError(f"judge_result に必須項目がありません: {e.args[0]}") from e
