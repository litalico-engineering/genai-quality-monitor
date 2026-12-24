"""契約スキーマ（schemas/）で、届いたイベントを検証する。

スキーマは $id（URN）で互いを参照するので、まとめて登録してから使う（schemas/README.md）。

検証先は event_type で選ぶ。event-v1 の oneOf にかけると、違反が「どの枝にも当てはまらない」の
1件にまとまり、違反の場所が分からないため。契約の4種類以外だけを event-v1 にかける
（どの枝にも当てはまらず、違反になる）。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry, Resource

from .jsonl_lines import iter_jsonl_lines

EVENT_SCHEMA_ID = "urn:litalico:ai-quality:event:1.0"

SCHEMA_ID_BY_EVENT_TYPE: Mapping[str, str] = {
    "llm_invocation": "urn:litalico:ai-quality:llm-invocation:1.0",
    "feedback": "urn:litalico:ai-quality:feedback:1.0",
    "agent_step": "urn:litalico:ai-quality:agent-step:1.0",
    "review_result": "urn:litalico:ai-quality:review-result:1.0",
}

# pipeline は event_type を持たないが、llm-invocation と feedback が参照する
REQUIRED_SCHEMA_IDS = frozenset(
    {EVENT_SCHEMA_ID, "urn:litalico:ai-quality:pipeline:1.0", *SCHEMA_ID_BY_EVENT_TYPE.values()}
)

OUT_OF_SCOPE_EVENT_TYPES = frozenset({"agent_step", "review_result"})

UNREADABLE_JSON = (
    "JSON として扱えません（NaN・無限大・壊れた文字・桁の多すぎる整数・深すぎる入れ子のどれか）"
)
TOO_DEEP = "入れ子が深すぎて検証できません"


@dataclass(frozen=True)
class SchemaViolation:
    """違反の場所1つ。path は項目の場所（例: identity.trace_id）。根なら空文字。message に入力の値は入れない。"""

    path: str
    message: str


@dataclass(frozen=True)
class EventLine:
    """違反の無い1行。lineno は 1 から数える。"""

    lineno: int
    payload: dict[str, Any]


@dataclass(frozen=True)
class RejectedLine:
    """違反のある1行。違反の場所がいくつあっても、件数は1件と数える。"""

    lineno: int
    violations: list[SchemaViolation]


@dataclass(frozen=True)
class FileValidation:
    """ファイルの検証結果。どの行も、3つのうち1つにだけ入る。"""

    accepted: list[EventLine]
    rejected: list[RejectedLine]
    out_of_scope: list[EventLine]  # 契約は通るが保存しない agent_step・review_result（R6）


class ContractValidator:
    def __init__(self, schema_dir: str | Path) -> None:
        schemas = {}
        for path in sorted(Path(schema_dir).glob("*.schema.json")):
            schema = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            schemas[schema["$id"]] = schema
        # ここで見ないと、欠けたスキーマを使う行が来たところで例外になり、全体が止まる
        missing = sorted(REQUIRED_SCHEMA_IDS - schemas.keys())
        if missing:
            raise FileNotFoundError(f"スキーマがありません: {', '.join(missing)}（{schema_dir}）")
        registry = Registry().with_resources(
            (uri, Resource.from_contents(schema)) for uri, schema in schemas.items()
        )
        # FormatChecker を渡さないと、日時の形（タイムゾーンの有無など）が検査されない（V3）
        self._validators = {
            uri: Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())
            for uri, schema in schemas.items()
        }

    def validate(self, payload: Any) -> list[SchemaViolation]:
        """1件を検証し、違反の一覧を返す。違反が無ければ空。"""
        event_type = payload.get("event_type") if isinstance(payload, Mapping) else None
        uri = EVENT_SCHEMA_ID
        # 配列などで辞書を引くと TypeError になり、1行の誤りで全体が止まるため、文字列のときだけ引く（V4）
        if isinstance(event_type, str):
            uri = SCHEMA_ID_BY_EVENT_TYPE.get(event_type, EVENT_SCHEMA_ID)
        violations = [
            SchemaViolation(
                path=".".join(str(p) for p in error.absolute_path),
                message=_message(error),
            )
            for error in self._validators[uri].iter_errors(payload)
        ]
        return sorted(violations, key=lambda v: (v.path, v.message))


def _message(error: ValidationError) -> str:
    """違反の理由。error.message には入力の値（会話の本文など）が入るので、契約の側の値だけで作る。"""
    if error.validator == "required":
        return error.message  # 入るのは契約の項目名だけ。どの項目が無いかが分かる
    return f"{error.validator}: {json.dumps(error.validator_value, ensure_ascii=False)}"


def _parse_line(text: str) -> Any:
    """1行を読む。後で保存できない値（NaN・無限大・片方だけのサロゲート）があれば ValueError。

    json.loads はこれらを通すので、書き出せるかで確かめる。通すと、後の保存や feedback_id の計算で止まる。
    """
    payload = json.loads(text)
    json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return payload


def validate_file(path: str | Path, validator: ContractValidator) -> FileValidation:
    """JSONL のファイルを1行ずつ検証する。違反の行があっても、後ろの行の検証を続ける。"""
    accepted: list[EventLine] = []
    rejected: list[RejectedLine] = []
    out_of_scope: list[EventLine] = []
    for line in iter_jsonl_lines(Path(path)):
        if line.text is None:
            rejected.append(RejectedLine(line.lineno, [SchemaViolation("", "UTF-8 として読めません")]))
            continue
        try:
            payload = _parse_line(line.text)
        except json.JSONDecodeError as e:
            rejected.append(RejectedLine(line.lineno, [SchemaViolation("", e.msg)]))
            continue
        except (ValueError, RecursionError):
            # 文法は正しくても、桁の多すぎる整数は ValueError、深すぎる入れ子は RecursionError になる
            rejected.append(RejectedLine(line.lineno, [SchemaViolation("", UNREADABLE_JSON)]))
            continue
        # 種類で分ける前に検証する。逆にすると、契約違反の agent_step などを対象外に数えてしまう
        try:
            violations = validator.validate(payload)
        except RecursionError:
            # JSON として読めた深さでも、検証のほうが先に限界になることがある
            violations = [SchemaViolation("", TOO_DEEP)]
        if violations:
            rejected.append(RejectedLine(line.lineno, violations))
        elif payload["event_type"] in OUT_OF_SCOPE_EVENT_TYPES:
            out_of_scope.append(EventLine(line.lineno, payload))
        else:
            accepted.append(EventLine(line.lineno, payload))
    return FileValidation(accepted, rejected, out_of_scope)
