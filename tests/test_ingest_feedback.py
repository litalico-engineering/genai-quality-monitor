"""人間フィードバックの保存と再送のテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の4節・9節のケース。
"""

from __future__ import annotations

import unittest
from typing import Any

from genai_quality_monitor.core.feedback_id import feedback_id


def _feedback(**overrides: Any) -> dict[str, Any]:
    """S6-F の入力。固定値の計算に使った1件なので、変えない。"""
    return {
        "schema_version": "1.0",
        "event_type": "feedback",
        "timestamp": "2026-12-23T01:00:00Z",
        "identity": {"product_id": "product-a", "message_id": "msg-001"},
        "feedback": {"rating": "thumbs_down", "comment": "回答が古い"},
        **overrides,
    }


class FeedbackIdTest(unittest.TestCase):
    def test_s6f_matches_value_calculated_by_platform(self) -> None:
        # 基盤（genai-quality-platform の functions/ingest.py）で計算した値
        expected = "4c1cdb4823bc2f6a6ad3edc8947cf49865892190ed7ef7d1b11b6c601f419f65"
        for name, payload in (
            ("届いたまま", _feedback()),
            (
                "基盤が書き込む項目がある",
                _feedback(feedback_id="架空の値", expires_at=1798000000),
            ),
        ):
            with self.subTest(name):
                self.assertEqual(feedback_id(payload), expected)


if __name__ == "__main__":
    unittest.main()
