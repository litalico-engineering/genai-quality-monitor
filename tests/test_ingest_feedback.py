"""人間フィードバックの保存と再送のテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の4節・9節のケース。
"""

from __future__ import annotations

import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.sqlite.feedbacks import save_feedback
from genai_quality_monitor.adapters.sqlite.invocations import connect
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


class SaveFeedbackTest(unittest.TestCase):
    def test_p3_feedback_without_invocation_is_saved_to_matching_columns(self) -> None:
        # 対応する LLM呼び出し記録が無くても落とさない（R3）
        full = _feedback(
            timestamp="2026-12-22T15:30:00Z",
            identity={
                "product_id": "product-a",
                "message_id": "msg-001",
                "trace_id": "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B",
            },
            feedback={
                "rating": "thumbs_down",
                "comment": "回答が古い",
                "category": "outdated",
            },
        )
        minimal = _feedback(feedback={"rating": "thumbs_up"})

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.db"
            with closing(connect(db)) as conn:
                self.assertTrue(save_feedback(conn, full))
                self.assertTrue(save_feedback(conn, minimal))
            with closing(connect(db)) as conn:  # 確定（commit）し忘れた行は見えない
                rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM feedbacks ORDER BY date_jst, rating")
                ]

        # feedback_id の値は S6-F で確かめている
        self.assertEqual(
            [row.pop("feedback_id") for row in rows],
            [feedback_id(full), feedback_id(minimal)],
        )
        self.assertEqual(
            rows,
            [
                {
                    "product_id": "product-a",
                    "message_id": "msg-001",
                    "trace_id": "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B",
                    "rating": "thumbs_down",
                    "comment": "回答が古い",
                    "category": "outdated",
                    "timestamp_jst": "2026-12-23T00:30:00+09:00",
                    "date_jst": "2026-12-23",  # UTC では 12/22
                },
                {
                    "product_id": "product-a",
                    "message_id": "msg-001",
                    "trace_id": None,
                    "rating": "thumbs_up",
                    "comment": None,
                    "category": None,
                    "timestamp_jst": "2026-12-23T10:00:00+09:00",
                    "date_jst": "2026-12-23",
                },
            ],
        )


if __name__ == "__main__":
    unittest.main()
