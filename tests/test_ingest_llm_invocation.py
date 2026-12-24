"""LLM呼び出し記録の保存と再送のテスト。

契約検証を通った記録を、漏れなくダブりなく SQLite に保存できるかを確かめる。
ID は docs/notes/dev-policy-2026-12-late/test-cases.md のケース。詳しい理由もそこにある。
評価の行・Judge に渡す条件（P1・T1・T4 の残り）は、評価を保存する PR で確かめる。
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

from genai_quality_monitor.adapters.contract_validator import (
    ContractValidator,
    validate_file,
)
from genai_quality_monitor.adapters.sqlite import invocations
from genai_quality_monitor.adapters.sqlite.invocations import SaveError, connect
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
        "identity": {
            "product_id": "product-a",
            "trace_id": TRACE_ID_1,
            "message_id": "msg-001",
        },
        "model": {"model_id": "answer-model-v1", "prompt_version": "prompt-v2"},
        "usage": {"input_tokens": 1500, "output_tokens": 350},
        "content": {"input_text": "架空の質問", "output_text": "架空の応答"},
        **overrides,
    }


def _minimal_invocation() -> dict[str, Any]:
    """必須の項目だけの記録。日時は JST で書き、UTC で届いた記録と同じ形で保存されるかを見る。"""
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
    """どのテストも「入力を保存する → 件数を見る → 保存された行を見る」の順に書く。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = ContractValidator(SCHEMA_DIR)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self._set_local_timezone_to_non_jst()

    def _set_local_timezone_to_non_jst(self) -> None:
        """日本の PC では、JST に直し忘れて PC の時刻を使っても、期待値と一致して気づけないため。"""
        self.addCleanup(
            time.tzset
        )  # 後に登録した env.stop が先に動き、元の TZ に戻してから呼ばれる
        env = mock.patch.dict(os.environ, {"TZ": "America/New_York"})
        env.start()
        self.addCleanup(env.stop)
        time.tzset()

    def _ingest(self, *events: dict[str, Any]) -> IngestResult:
        """events を1つの JSONL に書き、検証して保存する。コマンドの1回の実行に当たる。"""
        path = self.dir / "events.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        validation = validate_file(path, self.validator)
        # テストデータの誤りで保存されなかったのを、保存の誤りと見間違えないため
        self.assertEqual(validation.rejected, [])
        with closing(connect(self.dir / "test.db")) as conn:
            return ingest(conn, validation.accepted)

    def _rows(self, table: str) -> list[dict[str, Any]]:
        """接続を開き直して、保存された行を読む。確定（commit）し忘れた行は見えない。"""
        with closing(connect(self.dir / "test.db")) as conn:
            return [
                dict(r)
                for r in conn.execute(f"SELECT * FROM {table} ORDER BY trace_id")
            ]

    # P1：保存した列が、入力の値と一致する
    def test_p1_full_invocation_is_saved_to_matching_columns(self) -> None:
        result = self._ingest(_full_invocation())

        self.assertEqual(result, IngestResult(saved=1, duplicates=0, not_saved=0))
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
                    "timestamp_utc": "2026-12-22T15:30:00+00:00",
                    "date_jst": "2026-12-23",  # 集計で数える日。UTC では 12/22
                }
            ],
        )
        self.assertEqual(
            self._rows("contents"),
            [
                {
                    "trace_id": TRACE_ID_1,
                    "input_text": "架空の質問",
                    "output_text": "架空の応答",
                }
            ],
        )

    def test_p1_t1_missing_optional_items_are_saved_as_null(self) -> None:
        # T1（content が無い）も、ここで一緒に確かめる
        result = self._ingest(_minimal_invocation())

        self.assertEqual(result, IngestResult(saved=1, duplicates=0, not_saved=0))
        self.assertEqual(
            self._rows("llm_invocations"),
            [
                {
                    "trace_id": TRACE_ID_2,
                    "product_id": "product-b",
                    "message_id": None,
                    "model_id": "answer-model-v3",
                    "prompt_version": None,
                    "input_tokens": 20,
                    "output_tokens": 7,
                    "content_ref": None,
                    "timestamp_utc": "2026-12-23T23:00:00+00:00",
                    "date_jst": "2026-12-24",
                }
            ],
        )
        self.assertEqual(self._rows("contents"), [])

    def test_t4_content_with_only_s3_uri_has_content_ref(self) -> None:
        result = self._ingest(
            _full_invocation(content={"input_s3_uri": "s3://example-bucket/input.json"})
        )

        self.assertEqual(result, IngestResult(saved=1, duplicates=0, not_saved=0))
        self.assertEqual(
            [r["content_ref"] for r in self._rows("llm_invocations")], [TRACE_ID_1]
        )
        self.assertEqual(
            self._rows("contents"),
            [{"trace_id": TRACE_ID_1, "input_text": None, "output_text": None}],
        )

    def test_p8_lowercase_timestamp_is_saved(self) -> None:
        # 契約は小文字の t と z も通す。保存で例外になると、後ろの記録まで漏れる
        result = self._ingest(
            _full_invocation(timestamp="2026-12-22t15:30:00z"), _minimal_invocation()
        )

        self.assertEqual(result, IngestResult(saved=2, duplicates=0, not_saved=0))
        self.assertEqual(
            [
                (r["trace_id"], r["timestamp_utc"], r["date_jst"])
                for r in self._rows("llm_invocations")
            ],
            [
                (TRACE_ID_1, "2026-12-22T15:30:00+00:00", "2026-12-23"),
                (TRACE_ID_2, "2026-12-23T23:00:00+00:00", "2026-12-24"),
            ],
        )

    # S1-L・S2-L：同じ記録が2回届いても、1行のまま
    def test_s1l_same_line_twice_in_one_file_is_one_row(self) -> None:
        result = self._ingest(_full_invocation(), _full_invocation())

        self.assertEqual(result, IngestResult(saved=1, duplicates=1, not_saved=0))
        self.assertEqual(len(self._rows("llm_invocations")), 1)
        self.assertEqual(len(self._rows("contents")), 1)

    def test_s2l_same_file_twice_does_not_add_rows(self) -> None:
        # 日次処理のやり直しに当たる。_ingest は毎回接続を開き直すので、2回目は前回の保存分を
        # DB のファイルから見つけるしかない。2件にするのは、重複が何件でも1件と数える誤りを見つけるため
        events = [_full_invocation(), _minimal_invocation()]

        first = self._ingest(*events)
        rows_after_first = (self._rows("llm_invocations"), self._rows("contents"))
        second = self._ingest(*events)
        rows_after_second = (self._rows("llm_invocations"), self._rows("contents"))

        self.assertEqual(first, IngestResult(saved=2, duplicates=0, not_saved=0))
        self.assertEqual(second, IngestResult(saved=0, duplicates=2, not_saved=0))
        self.assertEqual(rows_after_second, rows_after_first)

    # P9・P10：llm_invocations と contents の片方だけが残らない
    def test_p9_interruption_between_tables_leaves_neither(self) -> None:
        insert = invocations._insert_if_absent

        def stop_after_contents(conn: Any, table: str, *args: Any) -> bool:
            if table == "llm_invocations":
                raise KeyboardInterrupt
            return insert(conn, table, *args)

        with mock.patch.object(invocations, "_insert_if_absent", stop_after_contents):
            with self.assertRaises(KeyboardInterrupt):
                self._ingest(_full_invocation())
        self.assertEqual(self._rows("contents"), [])
        self.assertEqual(self._rows("llm_invocations"), [])

        result = self._ingest(_full_invocation())

        self.assertEqual(result, IngestResult(saved=1, duplicates=0, not_saved=0))
        self.assertEqual(len(self._rows("contents")), 1)
        self.assertEqual(len(self._rows("llm_invocations")), 1)

    def test_p10_content_ref_without_contents_is_rejected(self) -> None:
        self._ingest(_minimal_invocation())  # contents には行ができない

        with closing(connect(self.dir / "test.db")) as conn:
            with self.assertRaises(sqlite3.IntegrityError), conn:
                conn.execute("UPDATE llm_invocations SET content_ref = trace_id")

        self.assertEqual([r["content_ref"] for r in self._rows("llm_invocations")], [None])

    # P11：契約は通るが、SQLite の整数に入らない
    def test_p11_too_large_token_count_stops_with_clear_error(self) -> None:
        for column in ("input_tokens", "output_tokens"):
            with self.subTest(column):
                usage = {"input_tokens": 1500, "output_tokens": 350, column: 2**63}

                with self.assertRaisesRegex(SaveError, f"{TRACE_ID_1}.*{column}"):
                    self._ingest(_minimal_invocation(), _full_invocation(usage=usage))

                # 前の記録は残り、保存できない記録は contents にも残らない
                self.assertEqual(
                    [r["trace_id"] for r in self._rows("llm_invocations")], [TRACE_ID_2]
                )
                self.assertEqual(self._rows("contents"), [])

    # 保存しない種類のイベント
    def test_v7_out_of_scope_events_are_not_saved(self) -> None:
        # 「対象外」2件に数えることは test_contract_validation.py で確かめている
        agent_step, review_result = (
            json.loads((VALID_DIR / name).read_text(encoding="utf-8"))
            for name in ("agent-step.json", "review-result.json")
        )

        result = self._ingest(agent_step, review_result)

        self.assertEqual(result, IngestResult(saved=0, duplicates=0, not_saved=0))
        self.assertEqual(self._rows("llm_invocations"), [])
        self.assertEqual(self._rows("contents"), [])

    def test_feedback_is_counted_as_not_saved(self) -> None:
        # 人間フィードバックの保存はまだ無い。黙って捨てず、件数に出す
        result = self._ingest(_feedback(), _feedback(), _full_invocation())

        self.assertEqual(result, IngestResult(saved=1, duplicates=0, not_saved=2))
        self.assertEqual(
            [r["trace_id"] for r in self._rows("llm_invocations")], [TRACE_ID_1]
        )


if __name__ == "__main__":
    unittest.main()
