"""架空データを通しで流した結果を、sql/mock/ の SQL で期待値と照合するテスト。"""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import chdir, closing, redirect_stdout
from pathlib import Path

from genai_quality_monitor.adapters.sqlite.invocations import connect
from genai_quality_monitor.cli.run import main

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql" / "mock"
TRACE_ID_A = "product-a_chat_01KD7A0000000000000000000A"
TRACE_ID_D = "product-a_chat_01KD7A0000000000000000000D"


class MockCheckSqlTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.db"
        with chdir(ROOT), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--db", str(self.db)]), 0)

    def _mismatches(self, change: str | None = None) -> list[tuple[str, str, str]]:
        """change で DB を書き換えてから照合し、一致しなかった (表, key, 列) を返す。"""
        with closing(connect(self.db)) as conn:
            if change:
                conn.execute("PRAGMA foreign_keys = OFF")
                self.assertEqual(conn.execute(change).rowcount, 1)
                conn.commit()
            for name in ("expected.sql", "check.sql"):
                conn.executescript((SQL / name).read_text(encoding="utf-8"))
            total = conn.execute("SELECT count(*) FROM temp.checked").fetchone()[0]
            self.assertGreater(total, 0)  # 何も照合しないまま通るのを防ぐ
            rows = conn.execute(
                "SELECT table_name, key, col FROM temp.checked WHERE NOT is_match ORDER BY no"
            )
            return [tuple(row) for row in rows]

    def test_all_values_match(self) -> None:
        self.assertEqual(self._mismatches(), [])

    def test_changed_value_is_found(self) -> None:
        change = f"UPDATE evaluations SET judge_model_id = 'x' WHERE trace_id = '{TRACE_ID_A}'"

        self.assertEqual(
            self._mismatches(change), [("evaluations", TRACE_ID_A, "judge_model_id")]
        )

    def test_changed_score_is_found(self) -> None:
        # 止める前の値と食い違う行は DB が弾くので、一緒に変える
        change = (
            "UPDATE evaluations SET adjusted_score = 2.5, adjusted_score_unclamped = 2.5"
            f" WHERE trace_id = '{TRACE_ID_A}'"
        )

        self.assertEqual(
            self._mismatches(change), [("evaluations", TRACE_ID_A, "adjusted_score")]
        )

    def test_value_in_feedback_column_expected_to_be_empty_is_found(self) -> None:
        # 入力に無い値が保存されても、列を照合していなければ気づけない
        for column in ("trace_id", "category"):
            with self.subTest(column):
                self.setUp()  # 前の列の書き換えを残さない

                self.assertEqual(
                    self._mismatches(f"UPDATE feedbacks SET {column} = 'x'"),
                    [("feedbacks", "msg-001", column)],
                )

    def test_missing_row_is_found_even_where_empty_is_expected(self) -> None:
        # D の content_ref は期待値が空。行ごと無いときに、空同士で一致にしない
        mismatches = self._mismatches(
            f"DELETE FROM llm_invocations WHERE trace_id = '{TRACE_ID_D}'"
        )

        self.assertIn(("llm_invocations", "", "行数"), mismatches)
        self.assertIn(("llm_invocations", TRACE_ID_D, "content_ref"), mismatches)


if __name__ == "__main__":
    unittest.main()
