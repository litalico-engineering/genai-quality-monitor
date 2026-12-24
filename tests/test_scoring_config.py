"""スコア設定（YAML）を読むテスト。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from genai_quality_monitor.adapters.scoring_config import read_scoring_config
from genai_quality_monitor.core.models import (
    ProductOverride,
    ProductScoringConfig,
    ScoringConfig,
)

CONFIG = """\
config_version: scoring-v5
normalization:
  ternary: {OK: 4.0, warning: 2.0, critical: 0.0}
  five_level: {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}
weights: {QC-01: 0.5}
excluded: [QC-02]
"""


class ReadScoringConfigTest(unittest.TestCase):
    def _read(self, text: str) -> ScoringConfig:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scoring.yaml"
            path.write_text(text, encoding="utf-8")
            return read_scoring_config(path)

    def test_yaml_is_read_to_config(self) -> None:
        self.assertEqual(
            self._read(CONFIG),
            ScoringConfig(ProductScoringConfig(
                config_version="scoring-v5",
                normalization={
                    "ternary": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
                    # YAML では数字のキーになるが、ラベルを引くときに合わせて文字列にする
                    "five_level": {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0},
                },
                weights={"QC-01": 0.5},
                excluded=frozenset({"QC-02"}),
            )),
        )

    def test_j18_overrides_are_read_by_product(self) -> None:
        overrides = """\
overrides:
  product-b: {weights: {QC-02: 0.25}}
  product-c: {excluded: []}
"""
        self.assertEqual(
            self._read(CONFIG + overrides).overrides,
            {
                # 書いていない excluded は None（既定値のまま）。空の一覧とは意味が違う
                "product-b": ProductOverride(weights={"QC-02": 0.25}, excluded=None),
                "product-c": ProductOverride(weights={}, excluded=frozenset()),
            },
        )


if __name__ == "__main__":
    unittest.main()
