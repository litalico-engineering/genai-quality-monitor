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

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

EVENT_SCHEMA_ID = "urn:litalico:ai-quality:event:1.0"

SCHEMA_ID_BY_EVENT_TYPE: Mapping[str, str] = {
    "llm_invocation": "urn:litalico:ai-quality:llm-invocation:1.0",
    "feedback": "urn:litalico:ai-quality:feedback:1.0",
    "agent_step": "urn:litalico:ai-quality:agent-step:1.0",
    "review_result": "urn:litalico:ai-quality:review-result:1.0",
}


@dataclass(frozen=True)
class SchemaViolation:
    """違反の場所1つ。path は項目の場所（例: identity.trace_id）。根なら空文字。"""

    path: str
    message: str


class ContractValidator:
    def __init__(self, schema_dir: str | Path) -> None:
        schemas = {}
        for path in sorted(Path(schema_dir).glob("*.schema.json")):
            schema = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            schemas[schema["$id"]] = schema
        if EVENT_SCHEMA_ID not in schemas:
            raise FileNotFoundError(f"{EVENT_SCHEMA_ID} のスキーマがありません: {schema_dir}")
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
                message=error.message,
            )
            for error in self._validators[uri].iter_errors(payload)
        ]
        return sorted(violations, key=lambda v: (v.path, v.message))
