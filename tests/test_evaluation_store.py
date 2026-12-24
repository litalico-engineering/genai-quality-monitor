"""評価の保存のテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の9節のケース。
保存済みの記録を選んで評価する流れは、評価の流れの PR で確かめる。
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.sqlite.evaluations import save_evaluations
from genai_quality_monitor.adapters.sqlite.invocations import connect
from genai_quality_monitor.core.models import (
    Evaluation,
    InvocationMeta,
    QcJudgement,
    RawJudgeResult,
    ScoredJudgement,
    ScoreResult,
)

TRACE_ID_1 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"
TRACE_ID_2 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6C"
TRACE_ID_3 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6D"


def _evaluation(trace_id: str = TRACE_ID_1) -> Evaluation:
    """列の取り違えに気づけるよう、列ごとに違う値にする。QC-02 は算出対象から外している。"""
    return Evaluation(
        invocation=InvocationMeta(
            trace_id=trace_id,
            product_id="product-a",
            model_id="answer-model-v1",
            prompt_version="prompt-v2",
            date_jst="2026-12-23",  # 2026-12-22T15:30:00Z の呼び出し
        ),
        raw=RawJudgeResult(
            trace_id=trace_id,
            evaluated_at_utc=datetime.fromisoformat("2026-12-24T01:00:00+00:00"),
            output_format="ternary",
            judge_model_id="judge-model-v3",
            judge_prompt_version="judge-prompt-v4",
            qc_results={
                "QC-01": QcJudgement(label="warning", reason="架空の理由"),
                "QC-02": QcJudgement(label="critical"),
            },
        ),
        scored=ScoredJudgement(
            trace_id=trace_id,
            config_version="scoring-v5",
            result=ScoreResult(
                adjusted_score=3.0,
                flat_score=2.0,
                hard_gate_triggered=False,
                adjusted_score_unclamped=3.0,
                flat_score_unclamped=2.0,
            ),
            qc_scores={"QC-01": 2.0, "QC-02": None},
            qc_eligible={"QC-01": True, "QC-02": False},
        ),
    )


class SaveEvaluationsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.db"

    def _save(self, *evaluations: Evaluation) -> None:
        with closing(connect(self.db)) as conn:
            save_evaluations(conn, evaluations)

    def _rows(self) -> list[dict[str, Any]]:
        """接続を開き直して読む。確定（commit）し忘れた行は見えない。"""
        with closing(connect(self.db)) as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM evaluations")]

    def test_p2_evaluation_is_saved_to_matching_columns(self) -> None:
        self._save(_evaluation())

        (row,) = self._rows()
        # JSON の列は、空白やキーの順に左右されないよう、読み戻して比べる
        for column in ("qc_labels", "qc_reasons", "qc_scores", "qc_eligible"):
            row[column] = json.loads(row[column])
        self.assertEqual(
            row,
            {
                "trace_id": TRACE_ID_1,
                "product_id": "product-a",
                "date_jst": "2026-12-23",  # Judge が評価した日（12/24）ではない
                "adjusted_score": 3.0,
                "flat_score": 2.0,
                "hard_gate_triggered": 0,
                "adjusted_score_unclamped": 3.0,
                "flat_score_unclamped": 2.0,
                "model_id": "answer-model-v1",
                "prompt_version": "prompt-v2",
                "judge_model_id": "judge-model-v3",
                "judge_prompt_version": "judge-prompt-v4",
                "config_version": "scoring-v5",
                "qc_labels": {"QC-01": "warning", "QC-02": "critical"},
                "qc_reasons": {"QC-01": "架空の理由", "QC-02": None},
                "qc_scores": {"QC-01": 2.0, "QC-02": None},
                "qc_eligible": {"QC-01": True, "QC-02": False},
                "evaluated_at_utc": "2026-12-24T01:00:00+00:00",
            },
        )

    # P6・P7・P12：食い違った評価は例外になる。先に並べた正しい1件（TRACE_ID_2）も残らない
    def test_p6_missing_qc_key_is_rejected_and_nothing_is_saved(self) -> None:
        # 両方から欠けると、2つを比べるだけでは気づけない
        for name, missing in (
            ("qc_scores だけに無い", {"qc_scores": {"QC-01": 2.0}}),
            ("qc_eligible だけに無い", {"qc_eligible": {"QC-01": True}}),
            ("両方に無い", {"qc_scores": {"QC-01": 2.0}, "qc_eligible": {"QC-01": True}}),
        ):
            with self.subTest(name):
                broken = _evaluation()
                broken = replace(broken, scored=replace(broken.scored, **missing))

                with self.assertRaises(ValueError):
                    self._save(_evaluation(TRACE_ID_2), broken)

                self.assertEqual(self._rows(), [])

    def test_p7_inconsistent_score_is_rejected_and_nothing_is_saved(self) -> None:
        # 1列だけを食い違わせる。2列同時だと、片方の CHECK が抜けていても気づけない
        # 値の順は、調整後・フラット・即0点の印・止める前の調整後・止める前のフラット
        for name, result in (
            ("調整後が 4.0 を超える", ScoreResult(4.5, 4.0, False, 4.5, 4.0)),
            ("フラットが 4.0 を超える", ScoreResult(4.0, 4.5, False, 4.0, 4.5)),
            ("即0点なのに止める前の調整後がある", ScoreResult(0.0, 0.0, True, -2.0, None)),
            ("即0点なのに止める前のフラットがある", ScoreResult(0.0, 0.0, True, None, -2.0)),
            ("即0点なのに調整後が 0.0 でない", ScoreResult(3.0, 0.0, True, None, None)),
            ("調整後が止める前の値と違う", ScoreResult(3.0, 2.0, False, 2.0, 2.0)),
            ("フラットが止める前の値と違う", ScoreResult(3.0, 2.0, False, 3.0, 3.0)),
        ):
            with self.subTest(name):
                broken = _evaluation()
                broken = replace(broken, scored=replace(broken.scored, result=result))

                with self.assertRaises(sqlite3.IntegrityError):
                    self._save(_evaluation(TRACE_ID_2), broken)

                self.assertEqual(self._rows(), [])

    def test_p12_mismatched_trace_id_is_rejected_and_nothing_is_saved(self) -> None:
        # 片方だけを食い違わせる。両方同時だと、片方の比較が抜けていても気づけない
        other = _evaluation(TRACE_ID_3)
        for name, mismatched in (
            ("Judge の結果だけが別の呼び出し", {"raw": other.raw}),
            ("採点だけが別の呼び出し", {"scored": other.scored}),
        ):
            with self.subTest(name):
                broken = replace(_evaluation(), **mismatched)

                with self.assertRaises(ValueError):
                    self._save(_evaluation(TRACE_ID_2), broken)

                self.assertEqual(self._rows(), [])


if __name__ == "__main__":
    unittest.main()
