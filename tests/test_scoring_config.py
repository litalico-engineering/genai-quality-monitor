"""スコア設定（YAML）を読むテスト。

G7・J18 は docs/notes/dev-policy-2026-12-late/test-cases.md のケース。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from genai_quality_monitor.adapters.scoring_config import (
    ScoringConfigError,
    read_scoring_config,
)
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

    def test_g7_broken_config_is_error_with_place(self) -> None:
        for name, old, new, place in (
            ("点が空", "warning: 2.0", "warning: null", "$.normalization.ternary.warning"),
            ("点が文字列", "warning: 2.0", "warning: abc", "$.normalization.ternary.warning"),
            ("点が 4.0 を超える", "OK: 4.0", "OK: 5.0", "$.normalization.ternary.OK"),
            ("点が負", "critical: 0.0", "critical: -1", "$.normalization.ternary.critical"),
            ("重みが負", "QC-01: 0.5", "QC-01: -1", "$.weights"),
            ("重みが文字列", "QC-01: 0.5", "QC-01: abc", "$.weights"),
            ("重みが空", "QC-01: 0.5", "QC-01:", "$.weights"),
            ("重みが NaN", "QC-01: 0.5", "QC-01: .nan", "読めません"),
            ("重みが無限大", "QC-01: 0.5", "QC-01: .inf", "読めません"),
            ("excluded が一覧でない", "[QC-02]", "QC-02", "$.excluded"),
            ("項目が無い", "excluded: [QC-02]\n", "", "'excluded' is a required"),
            ("項目名の誤り", "excluded:", "exclude:", "'exclude' was unexpected"),
            ("YAML として読めない", "[QC-02]", "[QC-02", "読めません"),
            (
                "点の表は上書きできない",
                "excluded: [QC-02]",
                "excluded: [QC-02]\noverrides: {product-b: {normalization: {}}}",
                "$.overrides",
            ),
            (
                "上書きの重みが負",
                "excluded: [QC-02]",
                "excluded: [QC-02]\noverrides: {product-b: {weights: {QC-01: -1}}}",
                "$.overrides",
            ),
        ):
            with self.subTest(name):
                self.assertIn(old, CONFIG)  # 置き換わらないまま通るのを防ぐ
                with self.assertRaises(ScoringConfigError) as raised:
                    self._read(CONFIG.replace(old, new))
                self.assertIn(place, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
