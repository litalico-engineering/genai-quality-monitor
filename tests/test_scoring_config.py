"""スコア設定（YAML）を読むテスト。G5 は docs/notes/dev-policy-2026-12-late/test-cases.md の7節。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from genai_quality_monitor.adapters.scoring_config import (
    ScoringConfigError,
    read_scoring_config,
)
from genai_quality_monitor.core.models import ProductScoringConfig

CONFIG = """\
config_version: scoring-v5
normalization:
  ternary: {OK: 4.0, warning: 2.0, critical: 0.0}
  five_level: {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}
qcs:
  QC-01: {eligible: true, weight: 0.5}
  QC-02: {eligible: false, weight: 1.0}
"""


class ReadScoringConfigTest(unittest.TestCase):
    def _read(self, text: str) -> ProductScoringConfig:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scoring.yaml"
            path.write_text(text, encoding="utf-8")
            return read_scoring_config(path)

    def test_yaml_is_read_to_config(self) -> None:
        self.assertEqual(
            self._read(CONFIG),
            ProductScoringConfig(
                config_version="scoring-v5",
                normalization={
                    "ternary": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
                    # YAML では数字のキーになるが、ラベルを引くときに合わせて文字列にする
                    "five_level": {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0},
                },
                eligible={"QC-01": True, "QC-02": False},
                weights={"QC-01": 0.5, "QC-02": 1.0},
            ),
        )

    def test_g5_config_without_eligible_qc_is_rejected(self) -> None:
        with self.assertRaises(ScoringConfigError):
            self._read(CONFIG.replace("eligible: true", "eligible: false"))


if __name__ == "__main__":
    unittest.main()
