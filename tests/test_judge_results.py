"""Judge の結果のファイルを読むテスト。

形は docs/notes/dev-policy-2026-12-late/test-cases.md の5節。G1〜G4・G6 も同じ節のケース。
「DB には何も書かない」は、コマンドの PR で通して確かめる。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Collection
from datetime import datetime
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.judge_results import (
    JudgeResultError,
    read_judge_results,
)
from genai_quality_monitor.core.models import QcJudgement, RawJudgeResult

TRACE_ID_1 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"
TRACE_ID_2 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6C"
FORMATS = ("ternary", "five_level")


def _judge_result(trace_id: str = TRACE_ID_1, **overrides: Any) -> dict[str, Any]:
    return {
        "trace_id": trace_id,
        "evaluated_at": "2026-12-24T01:00:00Z",
        "output_format": "ternary",
        "judge": {"model_id": "judge-model-v3", "prompt_version": "judge-prompt-v4"},
        "qc_results": {
            "QC-01": {"label": "warning", "reason": "架空の理由"},
            "QC-02": {"label": "OK"},
        },
        **overrides,
    }


class ReadJudgeResultsTest(unittest.TestCase):
    def _read(
        self, *lines: str, output_formats: Collection[str] = FORMATS
    ) -> dict[str, RawJudgeResult]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "judge_results.jsonl"
            path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
            return read_judge_results(path, output_formats)

    def test_results_are_keyed_by_trace_id(self) -> None:
        five_level = _judge_result(
            TRACE_ID_2,
            evaluated_at="2026-12-24T10:00:00+09:00",
            output_format="five_level",
            qc_results={"QC-01": {"label": 4}},
        )

        results = self._read(json.dumps(_judge_result()), json.dumps(five_level))

        self.assertEqual(list(results), [TRACE_ID_1, TRACE_ID_2])
        self.assertEqual(
            results[TRACE_ID_1],
            RawJudgeResult(
                trace_id=TRACE_ID_1,
                evaluated_at_utc=datetime.fromisoformat("2026-12-24T01:00:00+00:00"),
                output_format="ternary",
                judge_model_id="judge-model-v3",
                judge_prompt_version="judge-prompt-v4",
                qc_results={
                    "QC-01": QcJudgement(label="warning", reason="架空の理由"),
                    "QC-02": QcJudgement(label="OK"),
                },
            ),
        )
        # 日時どうしは、同じ瞬間ならタイムゾーンが違っても等しいので、保存する文字列で比べる
        self.assertEqual(
            results[TRACE_ID_2].evaluated_at_utc.isoformat(), "2026-12-24T01:00:00+00:00"
        )
        self.assertEqual(results[TRACE_ID_2].output_format, "five_level")
        self.assertEqual(results[TRACE_ID_2].qc_results, {"QC-01": QcJudgement(label=4)})

    def test_g1_to_g4_broken_line_stops_with_line_number(self) -> None:
        without_judge = _judge_result(TRACE_ID_2)
        del without_judge["judge"]
        # json.dumps で作れない値は、目印を JSON の文字列のまま置き換えて作る
        with_mark = json.dumps(_judge_result(TRACE_ID_2, qc_results={"QC-01": {"label": "@"}}))
        for name, line in (
            ("G1 JSON として読めない", '{"trace_id": '),
            ("G1 必須の項目が無い", json.dumps(without_judge)),
            ("G1 片方だけのサロゲート", with_mark.replace('"@"', '"OK", "reason": "\\ud800"')),
            ("G1 桁の多すぎる整数", with_mark.replace('"@"', "9" * 5000)),
            ("G1 深すぎる入れ子", with_mark.replace('"@"', "[" * 200000 + "]" * 200000)),
            (
                "G2 タイムゾーンが無い",
                json.dumps(_judge_result(TRACE_ID_2, evaluated_at="2026-12-24T10:00:00")),
            ),
            ("G3 同じ trace_id が2行", json.dumps(_judge_result(TRACE_ID_1))),
            (
                "G4 知らない形式",
                json.dumps(_judge_result(TRACE_ID_2, output_format="ten_level")),
            ),
        ):
            with self.subTest(name):
                with self.assertRaisesRegex(JudgeResultError, "2行目"):
                    self._read(json.dumps(_judge_result()), line)

    def test_g6_readable_formats_are_decided_by_argument(self) -> None:
        five_level = json.dumps(_judge_result(output_format="five_level"))
        ten_level = json.dumps(_judge_result(output_format="ten_level"))

        with self.assertRaisesRegex(JudgeResultError, "1行目.*five_level"):
            self._read(five_level, output_formats=("ternary",))
        results = self._read(ten_level, output_formats=(*FORMATS, "ten_level"))
        self.assertEqual(results[TRACE_ID_1].output_format, "ten_level")


if __name__ == "__main__":
    unittest.main()
