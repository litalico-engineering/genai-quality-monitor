"""人間フィードバックの保存と再送のテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の4節・9節のケース。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.contract_validator import (
    ContractValidator,
    validate_file,
)
from genai_quality_monitor.adapters.sqlite.feedbacks import save_feedback
from genai_quality_monitor.adapters.sqlite.invocations import connect
from genai_quality_monitor.core.feedback_id import feedback_id
from genai_quality_monitor.usecases.ingest import IngestResult, SaveCounts, ingest

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"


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
                    "timestamp_utc": "2026-12-22T15:30:00+00:00",
                    "date_jst": "2026-12-23",  # UTC では 12/22
                },
                {
                    "product_id": "product-a",
                    "message_id": "msg-001",
                    "trace_id": None,
                    "rating": "thumbs_up",
                    "comment": None,
                    "category": None,
                    "timestamp_utc": "2026-12-23T01:00:00+00:00",
                    "date_jst": "2026-12-23",
                },
            ],
        )


class ResendFeedbackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = ContractValidator(SCHEMA_DIR)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def _ingest(self, *events: dict[str, Any]) -> IngestResult:
        """events を1つの JSONL に書き、検証して保存する。コマンドの1回の実行に当たる。"""
        path = self.dir / "events.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        validation = validate_file(path, self.validator)
        self.assertEqual(validation.rejected, [])  # テストデータの誤りに気づくため
        with closing(connect(self.dir / "test.db")) as conn:
            return ingest(conn, validation.accepted)

    def _ratings(self) -> list[str]:
        with closing(connect(self.dir / "test.db")) as conn:
            return [
                r["rating"]
                for r in conn.execute("SELECT rating FROM feedbacks ORDER BY rating")
            ]

    def test_s1f_s3f_same_feedback_in_one_file_is_one_row(self) -> None:
        for name, resent in (
            ("S1-F 同じ行", _feedback()),
            ("S3-F キーの順だけ違う", dict(reversed(_feedback().items()))),
        ):
            with self.subTest(name):
                self.setUp()

                result = self._ingest(_feedback(), resent)

                # LLM呼び出し記録の件数とは分けて数える
                self.assertEqual(result, IngestResult(SaveCounts(0, 0), SaveCounts(1, 1)))
                self.assertEqual(self._ratings(), ["thumbs_down"])

    def test_s2f_same_file_twice_does_not_add_rows(self) -> None:
        first = self._ingest(_feedback())
        second = self._ingest(_feedback())

        self.assertEqual(first.feedbacks, SaveCounts(saved=1, duplicates=0))
        self.assertEqual(second.feedbacks, SaveCounts(saved=0, duplicates=1))
        self.assertEqual(self._ratings(), ["thumbs_down"])

    def test_s4f_s5f_different_feedback_is_another_row(self) -> None:
        for name, another, ratings in (
            (
                "S4-F timestamp だけ違う",
                _feedback(timestamp="2026-12-23T01:00:01Z"),
                ["thumbs_down", "thumbs_down"],
            ),
            (
                "S5-F rating だけ違う",
                _feedback(feedback={"rating": "thumbs_up", "comment": "回答が古い"}),
                ["thumbs_down", "thumbs_up"],
            ),
        ):
            with self.subTest(name):
                self.setUp()

                result = self._ingest(_feedback(), another)

                self.assertEqual(result.feedbacks, SaveCounts(saved=2, duplicates=0))
                self.assertEqual(self._ratings(), ratings)


if __name__ == "__main__":
    unittest.main()
