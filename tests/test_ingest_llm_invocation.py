"""LLM呼び出し記録の保存と再送のテスト。

契約検証を通った記録を、漏れなくダブりなく SQLite に保存できるかを確かめる。
ID は docs/notes/dev-policy-2026-12-late/test-cases.md のケース。詳しい理由もそこにある。
評価の行・Judge に渡す条件（P1・T1・T4 の残り）は、評価を保存する PR で確かめる。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

from genai_quality_monitor.adapters.contract_validator import ContractValidator, validate_file
from genai_quality_monitor.adapters.sqlite.invocations import connect
from genai_quality_monitor.usecases.ingest import IngestResult, ingest

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
VALID_DIR = SCHEMA_DIR / "examples" / "valid"

TRACE_ID_1 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"
TRACE_ID_2 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6C"


def _full_invocation(**overrides: Any) -> dict[str, Any]:
    """任意の項目もそろった記録。列の取り違えに気づけるよう、列ごとに違う値にする。"""
    return {
        "schema_version": "1.0",
        "event_type": "llm_invocation",
        "timestamp": "2026-12-22T15:30:00Z",
        "identity": {"product_id": "product-a", "trace_id": TRACE_ID_1, "message_id": "msg-001"},
        "model": {"model_id": "answer-model-v1", "prompt_version": "prompt-v2"},
        "usage": {"input_tokens": 1500, "output_tokens": 350},
        "content": {"input_text": "架空の質問", "output_text": "架空の応答"},
        **overrides,
    }


def _minimal_invocation() -> dict[str, Any]:
    """必須の項目だけの記録。日時は JST で書き、UTC にそろえ忘れる誤りを見つける。"""
    return {
        "schema_version": "1.0",
        "event_type": "llm_invocation",
        "timestamp": "2026-12-24T08:00:00+09:00",
        "identity": {"product_id": "product-b", "trace_id": TRACE_ID_2},
        "model": {"model_id": "answer-model-v3"},
        "usage": {"input_tokens": 20, "output_tokens": 7},
    }


def _feedback() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_type": "feedback",
        "timestamp": "2026-12-23T11:01:00Z",
        "identity": {"product_id": "product-a", "message_id": "msg-001"},
        "feedback": {"rating": "thumbs_down"},
    }


class IngestLlmInvocationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = ContractValidator(SCHEMA_DIR)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        # UTC や JST に直し忘れ、実行環境の時刻を使う誤りを見つける。
        # 環境が JST だと日付（date_jst）の誤りに、UTC だと日時（timestamp_utc）の誤りに気づけない
        self.addCleanup(time.tzset)
        env = mock.patch.dict(os.environ, {"TZ": "America/New_York"})
        env.start()
        self.addCleanup(env.stop)
        time.tzset()

    def _run(self, *events: dict[str, Any]) -> IngestResult:
        """events を1つの JSONL に書き、検証して保存する。1回ごとに接続を開いて閉じる。"""
        path = self.dir / "events.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        validation = validate_file(path, self.validator)
        # 契約違反で保存されなかったのに、保存の誤りと見間違えないため
        self.assertEqual(validation.rejected, [])
        with closing(connect(self.dir / "test.db")) as conn:
            return ingest(conn, validation.accepted)

    def _rows(self, table: str) -> list[dict[str, Any]]:
        """保存した後に接続を開き直して読む。確定（commit）し忘れた行は見えない。"""
        with closing(connect(self.dir / "test.db")) as conn:
            return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY trace_id")]

    def test_p1_saved_columns_match_input(self) -> None:
        result = self._run(_full_invocation(), _minimal_invocation())
        self.assertEqual(result, IngestResult(saved=2, duplicates=0, not_saved=0))
        self.assertEqual(
            self._rows("llm_invocations"),
            [
                {
                    "trace_id": TRACE_ID_1,
                    "product_id": "product-a",
                    "message_id": "msg-001",
                    "model_id": "answer-model-v1",
                    "prompt_version": "prompt-v2",
                    "input_tokens": 1500,
                    "output_tokens": 350,
                    "content_ref": TRACE_ID_1,
                    "timestamp_utc": "2026-12-22T15:30:00Z",
                    "date_jst": "2026-12-23",
                },
                {
                    "trace_id": TRACE_ID_2,
                    "product_id": "product-b",
                    "message_id": None,
                    "model_id": "answer-model-v3",
                    "prompt_version": None,
                    "input_tokens": 20,
                    "output_tokens": 7,
                    "content_ref": None,  # T1：content が無ければ空
                    "timestamp_utc": "2026-12-23T23:00:00Z",
                    "date_jst": "2026-12-24",
                },
            ],
        )
        self.assertEqual(
            self._rows("contents"),
            [{"trace_id": TRACE_ID_1, "input_text": "架空の質問", "output_text": "架空の応答"}],
        )

    def test_p8_lowercase_timestamp_is_saved(self) -> None:
        # 契約は小文字も通す。保存で例外になると、後ろの記録まで漏れる
        result = self._run(_full_invocation(timestamp="2026-12-22t15:30:00z"), _minimal_invocation())
        self.assertEqual(result.saved, 2)
        row = self._rows("llm_invocations")[0]
        self.assertEqual(
            (row["timestamp_utc"], row["date_jst"]), ("2026-12-22T15:30:00Z", "2026-12-23")
        )

    def test_t1_no_content_leaves_content_ref_empty(self) -> None:
        self._run(_minimal_invocation())
        self.assertIsNone(self._rows("llm_invocations")[0]["content_ref"])
        self.assertEqual(self._rows("contents"), [])

    def test_t4_content_with_only_s3_uri_has_content_ref(self) -> None:
        self._run(_full_invocation(content={"input_s3_uri": "s3://example-bucket/input.json"}))
        self.assertEqual(self._rows("llm_invocations")[0]["content_ref"], TRACE_ID_1)
        self.assertEqual(
            self._rows("contents"),
            [{"trace_id": TRACE_ID_1, "input_text": None, "output_text": None}],
        )

    def test_s1l_same_line_twice_in_one_file_is_one_row(self) -> None:
        result = self._run(_full_invocation(), _full_invocation())
        self.assertEqual(result, IngestResult(saved=1, duplicates=1, not_saved=0))
        self.assertEqual(len(self._rows("llm_invocations")), 1)
        self.assertEqual(len(self._rows("contents")), 1)

    def test_s2l_same_file_twice_does_not_add_rows(self) -> None:
        # _run は毎回接続を開き直すので、2回目は前回の保存分をファイルから見つけるしかない。
        # 2件にするのは、重複が何件でも1件と数える誤りを見つけるため
        events = [_full_invocation(), _minimal_invocation()]
        first = self._run(*events)
        before = (self._rows("llm_invocations"), self._rows("contents"))
        second = self._run(*events)
        self.assertEqual(first, IngestResult(saved=2, duplicates=0, not_saved=0))
        self.assertEqual(second, IngestResult(saved=0, duplicates=2, not_saved=0))
        self.assertEqual((self._rows("llm_invocations"), self._rows("contents")), before)

    def test_v7_out_of_scope_events_are_not_saved(self) -> None:
        # 「対象外」2件に数えることは test_contract_validation.py で確かめている
        events = [
            json.loads((VALID_DIR / name).read_text(encoding="utf-8"))
            for name in ("agent-step.json", "review-result.json")
        ]
        self.assertEqual(self._run(*events), IngestResult(saved=0, duplicates=0, not_saved=0))
        self.assertEqual(self._rows("llm_invocations"), [])
        self.assertEqual(self._rows("contents"), [])

    def test_feedback_is_counted_as_not_saved(self) -> None:
        # 人間フィードバックの保存はまだ無い。黙って捨てず、件数に出す
        result = self._run(_feedback(), _feedback(), _full_invocation())
        self.assertEqual(result, IngestResult(saved=1, duplicates=0, not_saved=2))
        self.assertEqual(len(self._rows("llm_invocations")), 1)


if __name__ == "__main__":
    unittest.main()
