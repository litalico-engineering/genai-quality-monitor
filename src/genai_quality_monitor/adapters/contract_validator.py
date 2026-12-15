"""契約スキーマ（schemas/）で生イベントを検証する。

正本の契約（event-v1 とその $ref 先）と、モック用の暫定スキーマ（schemas/local/）を
referencing.Registry にまとめて登録し、$id（URN）で互いを解決できるようにする
（要件 前準備②。正本の scripts/validate_examples.py と同じやり方）。

検証先は event_type で選ぶ。event-v1 の oneOf にかけると、違反が「どの枝にも
当てはまらない」の1件にまとまって原因が読めないため。知らない event_type だけ
event-v1 にかける（どの枝にも当てはまらず、違反になる）。

ファイルを読むので、コアではなくアダプタに置く。EventSource の実装がこれを呼び、
違反を rejected() に入れる（F1・D-28）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from .jsonl_lines import iter_jsonl_lines

EVENT_SCHEMA_ID = "urn:litalico:ai-quality:event:1.0"

SCHEMA_ID_BY_EVENT_TYPE: Mapping[str, str] = {
    "llm_invocation": "urn:litalico:ai-quality:llm-invocation:1.0",
    "feedback": "urn:litalico:ai-quality:feedback:1.0",
    "agent_step": "urn:litalico:ai-quality:agent-step:1.0",
    "review_result": "urn:litalico:ai-quality:review-result:1.0",
    "judge_result": "urn:litalico:ai-quality:local:judge-result:0.1",
}


@dataclass(frozen=True)
class SchemaViolation:
    """1件の違反。path は違反した項目の場所（例: identity.trace_id）。根なら空文字。"""

    path: str
    message: str


class ContractValidator:
    def __init__(self, schema_dir: str | Path) -> None:
        schema_dir = Path(schema_dir)
        files = sorted(schema_dir.glob("*.schema.json")) + sorted(
            (schema_dir / "local").glob("*.schema.json")
        )
        if not files:
            raise FileNotFoundError(f"スキーマがありません: {schema_dir}")
        resources = []
        for path in files:
            schema = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            resources.append((schema["$id"], Resource.from_contents(schema)))
        registry = Registry().with_resources(resources)
        self._validators = {
            uri: Draft202012Validator(
                registry.contents(uri),
                registry=registry,
                format_checker=FormatChecker(),
            )
            for uri, _ in resources
        }
        if EVENT_SCHEMA_ID not in self._validators:
            raise FileNotFoundError(f"{EVENT_SCHEMA_ID} のスキーマがありません: {schema_dir}")

    def validate(self, payload: Any) -> list[SchemaViolation]:
        """違反の一覧を返す。違反が無ければ空。並びは項目の場所の順で決まる。"""
        event_type = payload.get("event_type") if isinstance(payload, Mapping) else None
        # 文字列でない event_type（配列・オブジェクトなど）は知らない種別と同じに扱う。そのまま辞書を引くと
        # 配列は TypeError になり、1行の誤りで全体が止まるため（D-28・D-85）
        uri = SCHEMA_ID_BY_EVENT_TYPE.get(event_type, EVENT_SCHEMA_ID) if isinstance(event_type, str) else EVENT_SCHEMA_ID
        validator = self._validators.get(uri, self._validators[EVENT_SCHEMA_ID])
        violations = [
            SchemaViolation(
                path=".".join(str(p) for p in error.absolute_path),
                message=error.message,
            )
            for error in validator.iter_errors(payload)
        ]
        return sorted(violations, key=lambda v: (v.path, v.message))


def stage_valid_lines(input_dir: Path, staged_dir: Path, validator: ContractValidator) -> list[str]:
    """input_dir の *.jsonl を1行ずつ検証し、違反の無い行だけを staged_dir の同名ファイルに書く。

    LocalFileEventSource はスキーマを検証しない設計なので、その手前で違反した行を落とす（SP-1）。
    benchmark_ で始まるファイル（ベンチマーク用 fixture）は取り込み対象ではないので扱わない。
    戻り値は落とした行の一覧（"ファイル:行 path メッセージ"）。
    """
    staged_dir.mkdir(parents=True, exist_ok=True)
    rejected: list[str] = []
    for file in sorted(input_dir.glob("*.jsonl")):
        if file.name.startswith("benchmark_"):
            continue
        kept: list[str] = []
        for line in iter_jsonl_lines(file):
            where = f"{file.name}:{line.lineno}"
            if line.text is None:
                rejected.append(f"{where} (root) {line.error}")
                continue
            try:
                violations = validator.validate(json.loads(line.text))
            except json.JSONDecodeError as e:
                rejected.append(f"{where} (root) {e.msg}")
                continue
            if violations:
                rejected.extend(f"{where} {v.path or '(root)'} {v.message}" for v in violations)
                continue
            kept.append(line.text)
        (staged_dir / file.name).write_text("".join(f"{x}\n" for x in kept), encoding="utf-8")
    return rejected
