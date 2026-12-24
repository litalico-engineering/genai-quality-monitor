"""コマンド1つで、架空データを端から端まで流すテスト。

入力は data/mock_input/、設定は config/mock/scoring.yaml（QC-01 の重みは 0.5、ほかは 1.0）。
期待値は手計算の値。G1・G5・G6・J13・P11 は docs/notes/dev-policy-2026-12-late/test-cases.md のケース。
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import chdir, closing, redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.sqlite.invocations import connect
from genai_quality_monitor.cli.run import main

ROOT = Path(__file__).resolve().parents[1]
MOCK_INPUT = ROOT / "data" / "mock_input"
MOCK_CONFIG = ROOT / "config" / "mock" / "scoring.yaml"
TABLES = ("contents", "llm_invocations", "evaluations", "feedbacks")


def _trace_id(last: str) -> str:
    return f"product-a_chat_01KD7A0000000000000000000{last}"


class RunCommandTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "out" / "test.db"

    def _run(
        self,
        *,
        events: Path = MOCK_INPUT / "events.jsonl",
        judge_results: Path = MOCK_INPUT / "judge_results.jsonl",
        config: Path = MOCK_CONFIG,
    ) -> tuple[int, str, str]:
        """終了コード・標準出力・標準エラーを返す。"""
        args = {
            "--events": events,
            "--judge-results": judge_results,
            "--config": config,
            "--schemas": ROOT / "schemas",
            "--db": self.db,
        }
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = main([str(x) for pair in args.items() for x in pair])
        return code, out.getvalue(), err.getvalue()

    def _tables(self) -> dict[str, list[dict[str, Any]]]:
        with closing(connect(self.db)) as conn:
            return {
                table: [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
                for table in TABLES
            }

    def test_mock_data_is_scored_and_saved(self) -> None:
        code, out, _ = self._run()

        self.assertEqual(code, 0)  # 契約違反や評価エラーがあっても 0
        self.assertEqual(
            out.splitlines(),
            [
                "契約検証: 通過 8 / 違反 1 / 対象外 1",
                "LLM呼び出し記録: 保存 5 / 重複 1",
                "人間フィードバック: 保存 1 / 重複 1",
                "評価: 保存 3 / 入出力がそろわない 1 / エラー 1",
                "契約違反:",
                '  5行目 timestamp: format: "date-time"',
                "評価エラー:",
                f"  missing_judge_result trace_id={_trace_id('E')}",
            ],
        )
        tables = self._tables()
        self.assertEqual(
            {table: len(rows) for table, rows in tables.items()},
            {"contents": 4, "llm_invocations": 5, "evaluations": 3, "feedbacks": 1},
        )
        columns = ("trace_id", "date_jst", "adjusted_score", "flat_score", "hard_gate_triggered")
        self.assertEqual(
            [tuple(row[c] for c in columns) for row in tables["evaluations"]],
            [
                (_trace_id("A"), "2026-12-23", 3.0, 2.0, 0),
                (_trace_id("B"), "2026-12-23", 0.0, 0.0, 1),
                (_trace_id("C"), "2026-12-23", 3.75, 3.5, 0),
            ],
        )

    def test_default_paths_point_to_mock_data(self) -> None:
        # 引数なしで動くことを確かめる。保存先だけは、作業フォルダを汚さないように変える
        with chdir(ROOT), redirect_stdout(io.StringIO()) as out:
            code = main(["--db", str(self.db)])

        self.assertEqual(code, 0)
        self.assertIn("評価: 保存 3 /", out.getvalue())

    def test_error_list_shows_qc(self) -> None:
        # どの QC を直せばよいか分かるようにする（J8）
        judge_results = self.dir / "judge_results.jsonl"
        judge_results.write_text(
            (MOCK_INPUT / "judge_results.jsonl")
            .read_text(encoding="utf-8")
            .replace('"label": "warning"', '"label": "unknown"'),
            encoding="utf-8",
        )

        _, out, _ = self._run(judge_results=judge_results)

        self.assertIn(f"  unknown_label trace_id={_trace_id('A')} qc_id=QC-01\n", out)

    def test_second_run_changes_nothing(self) -> None:
        self._run()
        tables_after_first = self._tables()

        code, out, _ = self._run()

        self.assertEqual(code, 0)
        self.assertIn("LLM呼び出し記録: 保存 0 / 重複 6", out)
        self.assertIn("人間フィードバック: 保存 0 / 重複 2", out)
        # 直していないので、そろわない件とエラーの件は2回目も出る
        self.assertIn("評価: 保存 0 / 入出力がそろわない 1 / エラー 1", out)
        self.assertEqual(self._tables(), tables_after_first)

    def test_p11_unsavable_record_stops_and_rerun_saves_the_rest(self) -> None:
        lines = (MOCK_INPUT / "events.jsonl").read_text(encoding="utf-8").splitlines()
        too_large = json.loads(lines[1])
        too_large["usage"]["input_tokens"] = 2**63
        events = self.dir / "events.jsonl"
        events.write_text("\n".join([lines[0], json.dumps(too_large), *lines[2:]]) + "\n")

        code, out, err = self._run(events=events)

        self.assertEqual((code, out), (1, ""))
        self.assertIn(f"trace_id={too_large['identity']['trace_id']}", err)
        tables = self._tables()
        self.assertEqual(
            {table: len(rows) for table, rows in tables.items()},
            {"contents": 1, "llm_invocations": 1, "evaluations": 0, "feedbacks": 0},
        )

        # 直したファイルでやり直すと、止まった記録も後ろの記録もそろう
        self.assertEqual(self._run()[0], 0)
        self.assertEqual(
            {table: len(rows) for table, rows in self._tables().items()},
            {"contents": 4, "llm_invocations": 5, "evaluations": 3, "feedbacks": 1},
        )

    def _config_with(self, old: str, new: str) -> Path:
        text = MOCK_CONFIG.read_text(encoding="utf-8")
        assert old in text, old  # 置き換わらないまま通るのを防ぐ
        path = self.dir / "scoring.yaml"
        path.write_text(text.replace(old, new), encoding="utf-8")
        return path

    def test_j13_changed_point_in_config_changes_score(self) -> None:
        # C は five_level で、QC-01 だけが 4。4 の点を 3.0 から 2.0 に変える
        code, _, _ = self._run(config=self._config_with("4: 3.0", "4: 2.0"))

        self.assertEqual(code, 0)
        scores = {
            row["trace_id"]: (row["adjusted_score"], row["flat_score"])
            for row in self._tables()["evaluations"]
        }
        self.assertEqual(scores[_trace_id("C")], (3.0, 2.0))

    def test_g6_format_removed_from_config_stops_before_writing(self) -> None:
        code, out, err = self._run(config=self._config_with("five_level:", "other_level:"))

        self.assertEqual((code, out), (1, ""))
        self.assertIn("five_level", err)
        self.assertFalse(self.db.exists())

    def test_g1_g5_broken_input_stops_before_writing(self) -> None:
        broken_results = self.dir / "judge_results.jsonl"
        broken_results.write_text('{"trace_id": \n', encoding="utf-8")
        no_eligible = self.dir / "scoring.yaml"
        no_eligible.write_text(
            MOCK_CONFIG.read_text(encoding="utf-8").replace(
                "eligible: true", "eligible: false"
            ),
            encoding="utf-8",
        )
        for name, kwargs, message in (
            ("G1", {"judge_results": broken_results}, "1行目"),
            ("G5", {"config": no_eligible}, "算出対象の QC が1つもありません"),
        ):
            with self.subTest(name):
                code, out, err = self._run(**kwargs)

                self.assertEqual((code, out), (1, ""))
                self.assertIn(message, err)
                self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
