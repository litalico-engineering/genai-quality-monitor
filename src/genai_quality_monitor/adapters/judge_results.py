"""Judge の結果のファイル（JSONL）を読む。

基盤に judge_result の契約は無いので、モック用の形をここに置く。契約（schemas/）には入れない。
"""

from __future__ import annotations

import json
from collections.abc import Collection
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from ..core.models import QcJudgement, RawJudgeResult
from ..core.timeutil import parse_utc
from .jsonl_lines import JsonlLine, iter_jsonl_lines, parse_json_text

# label の値は検査しない。読めないラベルは、その1件だけのエラーにする（J8）
# output_format の値は、スコア設定で決まるので _parse で検査する（G6）
_VALIDATOR = Draft202012Validator(
    {
        "type": "object",
        "required": ["trace_id", "evaluated_at", "output_format", "judge", "qc_results"],
        "properties": {
            "trace_id": {"type": "string"},
            "evaluated_at": {"type": "string", "format": "date-time"},
            "output_format": {"type": "string"},
            "judge": {
                "type": "object",
                "required": ["model_id", "prompt_version"],
                "properties": {
                    "model_id": {"type": "string"},
                    "prompt_version": {"type": "string"},
                },
            },
            "qc_results": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "required": ["label"],
                    "properties": {"reason": {"type": ["string", "null"]}},
                },
            },
        },
    },
    # 渡さないと、タイムゾーンの無い日時が通る（G2）
    format_checker=FormatChecker(),
)


class JudgeResultError(ValueError):
    """結果のファイルが壊れている。飛ばすと J9 と見分けられないので、全体を止める。"""


def read_judge_results(
    path: str | Path, output_formats: Collection[str]
) -> dict[str, RawJudgeResult]:
    """trace_id で引ける形にして返す。壊れた行があれば、行番号の付いた JudgeResultError。

    output_formats は、スコア設定に点の表がある形式。それ以外の形式の行も、壊れた行とみなす（G4）。
    """
    results: dict[str, RawJudgeResult] = {}
    for line in iter_jsonl_lines(Path(path)):
        payload = _parse(line, output_formats)
        trace_id = payload["trace_id"]
        if trace_id in results:
            raise _error(line, f"trace_id が前の行と同じです: {trace_id}")
        results[trace_id] = _to_raw(payload)
    return results


def _parse(line: JsonlLine, output_formats: Collection[str]) -> dict[str, Any]:
    if line.text is None:
        raise _error(line, "UTF-8 として読めません")
    try:
        payload = parse_json_text(line.text)
    except json.JSONDecodeError as e:
        raise _error(line, f"JSON として読めません: {e.msg}") from e
    except (ValueError, RecursionError) as e:
        # 文法は正しくても、片方だけのサロゲートや桁の多すぎる整数は ValueError、深すぎる入れ子は RecursionError
        raise _error(line, "読めないか、保存できない値があります") from e
    for violation in _VALIDATOR.iter_errors(payload):
        raise _error(line, f"{violation.json_path}: {violation.message}")
    if payload["output_format"] not in output_formats:
        raise _error(
            line,
            f"$.output_format: スコア設定に点の表が無い形式です: {payload['output_format']}",
        )
    return payload


def _to_raw(payload: dict[str, Any]) -> RawJudgeResult:
    return RawJudgeResult(
        trace_id=payload["trace_id"],
        evaluated_at_utc=parse_utc(payload["evaluated_at"]),
        output_format=payload["output_format"],
        judge_model_id=payload["judge"]["model_id"],
        judge_prompt_version=payload["judge"]["prompt_version"],
        qc_results={
            qc_id: QcJudgement(label=qc["label"], reason=qc.get("reason"))
            for qc_id, qc in payload["qc_results"].items()
        },
    )


def _error(line: JsonlLine, message: str) -> JudgeResultError:
    return JudgeResultError(f"Judge の結果の {line.lineno}行目: {message}")
