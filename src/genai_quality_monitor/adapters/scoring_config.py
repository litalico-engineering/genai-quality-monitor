"""スコア設定（YAML）を読む。全プロダクト共通の既定値と、プロダクトごとの上書き。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from ..core.models import ProductOverride, ProductScoringConfig, ScoringConfig

_WEIGHTS = {"type": "object", "additionalProperties": {"type": "number", "minimum": 0}}
_EXCLUDED = {"type": "array", "items": {"type": "string"}}

# 知らない項目も誤りにする。通すと、項目名の書き間違いに気づけないまま、既定値で採点する
_VALIDATOR = Draft202012Validator(
    {
        "type": "object",
        "required": ["config_version", "normalization", "weights", "excluded"],
        "additionalProperties": False,
        "properties": {
            "config_version": {"type": "string", "minLength": 1},
            "normalization": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": {"type": "number", "minimum": 0, "maximum": 4},
                },
            },
            "weights": _WEIGHTS,
            "excluded": _EXCLUDED,
            "overrides": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"weights": _WEIGHTS, "excluded": _EXCLUDED},
                },
            },
        },
    }
)


class ScoringConfigError(ValueError):
    """スコア設定が壊れている。誤った点で評価の行ができると、流し直しても直らないので、全体を止める。"""


def read_scoring_config(path: str | Path) -> ScoringConfig:
    """壊れていれば、直す場所を全部入れた ScoringConfigError（G7）。"""
    data = _parse(Path(path))
    default = ProductScoringConfig(
        config_version=data["config_version"],
        normalization=data["normalization"],
        weights=data["weights"],
        excluded=frozenset(data["excluded"]),
    )
    overrides = {
        product_id: _to_override(override)
        for product_id, override in data.get("overrides", {}).items()
    }
    return ScoringConfig(default, overrides)


def _parse(path: Path) -> dict[str, Any]:
    try:
        # JSON の形に直す。five_level の数字のキーが文字列にそろい、NaN・無限大は ValueError になる
        text = json.dumps(yaml.safe_load(path.read_text(encoding="utf-8")), allow_nan=False)
    except (yaml.YAMLError, ValueError, TypeError) as e:
        raise ScoringConfigError(f"スコア設定を読めません: {e}") from e
    data: dict[str, Any] = json.loads(text)
    problems = [f"{v.json_path}: {v.message}" for v in _VALIDATOR.iter_errors(data)]
    if problems:
        raise ScoringConfigError(f"スコア設定に誤りがあります: {' / '.join(sorted(problems))}")
    return data


def _to_override(data: dict[str, Any]) -> ProductOverride:
    # 書いていない excluded は None にする。空の一覧にすると、既定で外した QC が算出対象に戻る（J18）
    return ProductOverride(
        weights=data.get("weights", {}),
        excluded=frozenset(data["excluded"]) if "excluded" in data else None,
    )
