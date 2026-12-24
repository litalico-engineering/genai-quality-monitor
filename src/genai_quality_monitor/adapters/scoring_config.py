"""スコア設定（YAML）を読む。全プロダクト共通で1つ。"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..core.models import ProductScoringConfig, ScoringConfig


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
    return ScoringConfig(default)
