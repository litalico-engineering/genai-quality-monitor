"""スコア設定（YAML）を読む。全プロダクト共通で1つ。"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..core.models import ProductScoringConfig


class ScoringConfigError(ValueError):
    """この設定では正しく採点できない。"""


def read_scoring_config(path: str | Path) -> ProductScoringConfig:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    qcs = data["qcs"]
    config = ProductScoringConfig(
        config_version=data["config_version"],
        normalization={
            # five_level のラベルは YAML では数字のキーになるので、文字列にそろえる
            output_format: {str(label): score for label, score in table.items()}
            for output_format, table in data["normalization"].items()
        },
        eligible={qc_id: qc["eligible"] for qc_id, qc in qcs.items()},
        weights={qc_id: qc["weight"] for qc_id, qc in qcs.items()},
    )
    # 減点も即0点も起きず、全部 critical でも 4.0 点になるため（G5）
    if not any(config.eligible.values()):
        raise ScoringConfigError(f"算出対象の QC が1つもありません: {path}")
    return config
