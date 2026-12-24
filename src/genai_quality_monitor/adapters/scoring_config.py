"""スコア設定（YAML）を読む。全プロダクト共通の既定値と、プロダクトごとの上書き。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..core.models import ProductOverride, ProductScoringConfig, ScoringConfig


def read_scoring_config(path: str | Path) -> ScoringConfig:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    default = ProductScoringConfig(
        config_version=data["config_version"],
        normalization={
            # five_level のラベルは YAML では数字のキーになるので、文字列にそろえる
            output_format: {str(label): score for label, score in table.items()}
            for output_format, table in data["normalization"].items()
        },
        weights=dict(data["weights"]),
        excluded=frozenset(data["excluded"]),
    )
    overrides = {
        product_id: _to_override(override)
        for product_id, override in data.get("overrides", {}).items()
    }
    return ScoringConfig(default, overrides)


def _to_override(data: dict[str, Any]) -> ProductOverride:
    # 書いていない excluded は None にする。空の一覧にすると、既定で外した QC が算出対象に戻る（J18）
    return ProductOverride(
        weights=data.get("weights", {}),
        excluded=frozenset(data["excluded"]) if "excluded" in data else None,
    )
