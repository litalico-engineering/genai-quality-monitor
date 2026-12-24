"""保存済みの LLM呼び出し記録を評価するテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の7〜9節のケース。期待値もその表の値を直接書く。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Collection
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

from genai_quality_monitor.adapters.contract_validator import (
    ContractValidator,
    validate_file,
)
from genai_quality_monitor.adapters.judge_results import read_judge_results
from genai_quality_monitor.adapters.sqlite import invocations
from genai_quality_monitor.adapters.sqlite.invocations import connect
from genai_quality_monitor.core.errors import (
    ScoringError,
    ScoringErrorKind,
    ScoringProblem,
)
from genai_quality_monitor.core.models import (
    ProductOverride,
    ProductScoringConfig,
    ScoringConfig,
)
from genai_quality_monitor.usecases.evaluate import EvaluateResult, evaluate
from genai_quality_monitor.usecases.ingest import ingest

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
TRACE_ID_1 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"
TRACE_ID_2 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6C"
QC_IDS = ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")


def _event(trace_id: str = TRACE_ID_1, **overrides: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_type": "llm_invocation",
        "timestamp": "2026-12-22T15:30:00Z",
        "identity": {
            "product_id": "product-a",
            "trace_id": trace_id,
            "message_id": "msg-001",
        },
        "model": {"model_id": "answer-model-v1", "prompt_version": "prompt-v2"},
        "usage": {"input_tokens": 1500, "output_tokens": 350},
        "content": {"input_text": "架空の質問", "output_text": "架空の応答"},
        **overrides,
    }


def _content(input_text: str | None, output_text: str | None) -> dict[str, Any]:
    return _event(content={"input_text": input_text, "output_text": output_text})


def _judge_result(
    trace_id: str = TRACE_ID_1,
    *,
    missing: str | None = None,
    output_format: str = "ternary",
    default: Any = "OK",
    **labels: Any,
) -> dict[str, Any]:
    """断りの無い QC は default。違うラベルは QC_01="warning" のように渡す。"""
    by_qc = dict.fromkeys(QC_IDS, default) | {
        name.replace("_", "-"): label for name, label in labels.items()
    }
    return {
        "trace_id": trace_id,
        "evaluated_at": "2026-12-24T01:00:00Z",
        "output_format": output_format,
        "judge": {"model_id": "judge-model-v3", "prompt_version": "judge-prompt-v4"},
        "qc_results": {
            qc_id: {"label": label} for qc_id, label in by_qc.items() if qc_id != missing
        },
    }


def _config(
    *,
    excluded: Collection[str] = (),
    weights: dict[str, float] | None = None,
    overrides: dict[str, ProductOverride] | None = None,
) -> ScoringConfig:
    default = ProductScoringConfig(
        config_version="scoring-v5",
        normalization={
            "ternary": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
            "five_level": {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0},
        },
        weights=weights or {},
        excluded=frozenset(excluded),
    )
    return ScoringConfig(default, overrides or {})


class EvaluateFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = ContractValidator(SCHEMA_DIR)

    def setUp(self) -> None:
        self._new_db()

    def _new_db(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def _ingest(self, *events: dict[str, Any]) -> None:
        path = self._write("events.jsonl", events)
        validation = validate_file(path, self.validator)
        self.assertEqual(validation.rejected, [])  # テストデータの誤りに気づくため
        with closing(connect(self.dir / "test.db")) as conn:
            ingest(conn, validation.accepted)

    def _evaluate(
        self, *judge_results: dict[str, Any], config: ScoringConfig | None = None
    ) -> EvaluateResult:
        config = config or _config()
        path = self._write("judge_results.jsonl", judge_results)
        results = read_judge_results(path, config.default.normalization)
        with closing(connect(self.dir / "test.db")) as conn:
            return evaluate(conn, results, config)

    def _write(self, name: str, lines: tuple[dict[str, Any], ...]) -> Path:
        path = self.dir / name
        path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
        return path

    def _rows(self, table: str = "evaluations") -> list[dict[str, Any]]:
        with closing(connect(self.dir / "test.db")) as conn:
            return [
                dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY trace_id")
            ]

    # J1〜J6・J10・J11：保存された評価の行
    def test_j_scores_are_saved(self) -> None:
        warnings = {"QC_01": "warning", "QC_02": "warning", "QC_03": "warning"}
        # 期待値の順は、調整後・フラット・即0点の印・止める前の調整後・止める前のフラット
        for name, judge_result, config, expected in (
            ("J1", _judge_result(), _config(), (4.0, 4.0, 0, 4.0, 4.0)),
            ("J2", _judge_result(QC_01="warning"), _config(), (2.0, 2.0, 0, 2.0, 2.0)),
            (
                "J3",
                _judge_result(QC_01="warning"),
                _config(weights={"QC-01": 0.5}),
                (3.0, 2.0, 0, 3.0, 2.0),
            ),
            ("J4", _judge_result(**warnings), _config(), (0.0, 0.0, 0, -2.0, -2.0)),
            ("J5", _judge_result(QC_01="critical"), _config(), (0.0, 0.0, 1, None, None)),
            (
                "J10",
                _judge_result(output_format="five_level", default=5, QC_01=4),
                _config(),
                (3.5, 3.5, 0, 3.5, 3.5),
            ),
            (
                "J11",
                _judge_result(QC_01="warning"),
                _config(weights={"QC-01": 1.1}),
                (1.8, 2.0, 0, 1.8, 2.0),
            ),
        ):
            with self.subTest(name):
                self._new_db()
                self._ingest(_event())

                result = self._evaluate(judge_result, config=config)

                self.assertEqual(result.evaluated, 1)
                (row,) = self._rows()
                self.assertEqual(
                    (
                        row["adjusted_score"],
                        row["flat_score"],
                        row["hard_gate_triggered"],
                        row["adjusted_score_unclamped"],
                        row["flat_score_unclamped"],
                    ),
                    expected,
                )

    def test_j6_excluded_qc_is_saved_as_null(self) -> None:
        for label in ("critical", "unknown"):
            with self.subTest(label=label):
                self._new_db()
                self._ingest(_event())

                self._evaluate(_judge_result(QC_01=label), config=_config(excluded={"QC-01"}))

                (row,) = self._rows()
                self.assertEqual((row["adjusted_score"], row["flat_score"]), (4.0, 4.0))
                self.assertEqual(
                    json.loads(row["qc_scores"]),
                    dict.fromkeys(QC_IDS, 4.0) | {"QC-01": None},
                )
                self.assertEqual(
                    json.loads(row["qc_eligible"]),
                    dict.fromkeys(QC_IDS, True) | {"QC-01": False},
                )

    def test_j14_j15_qcs_in_judge_result_are_saved(self) -> None:
        for name, judge_result, score, qc_scores in (
            (
                "J14",
                _judge_result(QC_06="warning"),
                2.0,
                dict.fromkeys(QC_IDS, 4.0) | {"QC-06": 2.0},
            ),
            ("J15", _judge_result(missing="QC-05"), 4.0, dict.fromkeys(QC_IDS[:4], 4.0)),
        ):
            with self.subTest(name):
                self._new_db()
                self._ingest(_event())

                self._evaluate(judge_result)

                (row,) = self._rows()
                self.assertEqual((row["adjusted_score"], row["flat_score"]), (score, score))
                self.assertEqual(json.loads(row["qc_scores"]), qc_scores)
                self.assertEqual(
                    json.loads(row["qc_eligible"]), dict.fromkeys(qc_scores, True)
                )

    def test_j18_each_product_is_scored_with_its_own_config(self) -> None:
        # 上書きがあるのは product-b だけ。期待値は、product-a・product-b の順の調整後スコア
        for name, config, expected in (
            (
                "書いた QC の重みだけが変わる",
                _config(
                    weights={"QC-01": 0.5, "QC-02": 0.5},
                    overrides={"product-b": ProductOverride(weights={"QC-02": 0.25})},
                ),
                (2.0, 2.5),
            ),
            (
                "算出対象から外す",
                _config(overrides={"product-b": ProductOverride(excluded=frozenset({"QC-01"}))}),
                (0.0, 2.0),
            ),
            (
                "既定で外した QC を算出対象に戻す",
                _config(
                    excluded={"QC-01"},
                    overrides={"product-b": ProductOverride(excluded=frozenset())},
                ),
                (2.0, 0.0),
            ),
            (
                "重みだけの上書きでは、既定で外した QC は外れたまま",
                _config(
                    excluded={"QC-01"},
                    overrides={"product-b": ProductOverride(weights={"QC-02": 0.5})},
                ),
                (2.0, 3.0),
            ),
        ):
            with self.subTest(name):
                self._new_db()
                product_b = {"product_id": "product-b", "trace_id": TRACE_ID_2}
                self._ingest(_event(), _event(identity=product_b))

                self._evaluate(
                    *(
                        _judge_result(trace_id, QC_01="warning", QC_02="warning")
                        for trace_id in (TRACE_ID_1, TRACE_ID_2)
                    ),
                    config=config,
                )

                rows = self._rows()
                self.assertEqual([r["product_id"] for r in rows], ["product-a", "product-b"])
                self.assertEqual(tuple(r["adjusted_score"] for r in rows), expected)

    # J8・J9・J12・J16・J17：スコアにできない1件で全体を止めず、直せば次の実行で評価できる
    def test_j8_to_j17_error_is_listed_and_recovered_after_fix(self) -> None:
        unknown_label = ScoringErrorKind.UNKNOWN_LABEL
        five_level_with_ok = _judge_result(
            output_format="five_level", default=5, QC_01="OK"
        )
        for name, broken, problems in (
            ("J8", [_judge_result(QC_01="unknown")], [(unknown_label, "QC-01")]),
            ("J9", [], [(ScoringErrorKind.MISSING_JUDGE_RESULT, None)]),
            ("J12", [five_level_with_ok], [(unknown_label, "QC-01")]),
            (
                "J16",
                [_judge_result() | {"qc_results": {}}],
                [(ScoringErrorKind.NO_ELIGIBLE_QC, None)],
            ),
            (
                "J17",
                [_judge_result(QC_01="unknown", QC_03="unknown")],
                [(unknown_label, "QC-01"), (unknown_label, "QC-03")],
            ),
        ):
            with self.subTest(name):
                self._new_db()
                self._ingest(_event(TRACE_ID_1), _event(TRACE_ID_2))

                first = self._evaluate(*broken, _judge_result(TRACE_ID_2))

                self.assertEqual(first.evaluated, 1)
                self.assertEqual(
                    first.errors,
                    [ScoringError(TRACE_ID_1, tuple(ScoringProblem(*p) for p in problems))],
                )
                self.assertEqual([r["trace_id"] for r in self._rows()], [TRACE_ID_2])

                fixed = self._evaluate(_judge_result(TRACE_ID_1), _judge_result(TRACE_ID_2))

                self.assertEqual((fixed.evaluated, fixed.errors), (1, []))
                self.assertEqual(
                    [r["trace_id"] for r in self._rows()], [TRACE_ID_1, TRACE_ID_2]
                )

    # T1〜T5：入力と出力がそろわない記録は評価しない（R4）
    def test_t1_to_t4_incomplete_text_is_counted_and_not_evaluated(self) -> None:
        without_content = _event()
        del without_content["content"]
        for name, event, content_ref in (
            ("T1 content が無い", without_content, None),
            ("T2 入力が null", _content(None, "架空の応答"), TRACE_ID_1),
            ("T2 出力が null", _content("架空の質問", None), TRACE_ID_1),
            ("T3 入力が空文字", _content("", "架空の応答"), TRACE_ID_1),
            ("T3 出力が空文字", _content("架空の質問", ""), TRACE_ID_1),
            (
                "T4 S3 の URI だけ",
                _event(content={"input_s3_uri": "s3://example-bucket/input.json"}),
                TRACE_ID_1,
            ),
        ):
            with self.subTest(name):
                self._new_db()
                self._ingest(event)

                # Judge の結果も用意する。無いと、判定が抜けていても J9 のエラーで行ができない
                result = self._evaluate(_judge_result())

                self.assertEqual(
                    result, EvaluateResult(evaluated=0, incomplete=1, errors=[])
                )
                self.assertEqual(self._rows(), [])
                self.assertEqual(
                    [r["content_ref"] for r in self._rows("llm_invocations")],
                    [content_ref],
                )

    def test_t5_record_after_incomplete_one_is_evaluated(self) -> None:
        self._ingest(_event(TRACE_ID_1, content={"input_text": ""}), _event(TRACE_ID_2))

        # そろわない記録には Judge の結果が無いのがふつう。エラー（J9）には数えない
        result = self._evaluate(_judge_result(TRACE_ID_2))

        self.assertEqual(result, EvaluateResult(evaluated=1, incomplete=1, errors=[]))
        self.assertEqual(len(self._rows("llm_invocations")), 2)
        self.assertEqual([r["trace_id"] for r in self._rows()], [TRACE_ID_2])

    def test_every_incomplete_record_is_counted(self) -> None:
        # 何件あっても1件と数える誤りを見つけるため、2件にする
        self._ingest(*(_event(t, content={}) for t in (TRACE_ID_1, TRACE_ID_2)))

        self.assertEqual(self._evaluate().incomplete, 2)

    # P1・P2：LLM呼び出し記録の値が写る。message_id が無くても評価する（R5）
    def test_p1_p2_values_of_invocation_are_copied(self) -> None:
        self._ingest(
            _event(),
            _event(
                timestamp="2026-12-24T08:00:00+09:00",
                identity={"product_id": "product-b", "trace_id": TRACE_ID_2},
                model={"model_id": "answer-model-v6"},
            ),
        )

        self._evaluate(_judge_result(), _judge_result(TRACE_ID_2))

        columns = ("trace_id", "product_id", "date_jst", "model_id", "prompt_version")
        self.assertEqual(
            [tuple(row[c] for c in columns) for row in self._rows()],
            [
                (TRACE_ID_1, "product-a", "2026-12-23", "answer-model-v1", "prompt-v2"),
                (TRACE_ID_2, "product-b", "2026-12-24", "answer-model-v6", None),
            ],
        )

    # P4・P5：やり直しても、漏れずダブらない
    def test_p4_rerun_after_interruption_evaluates_once(self) -> None:
        insert = invocations.insert_if_absent

        def stop_after_contents(conn: Any, table: str, *args: Any) -> bool:
            if table == "llm_invocations":
                raise KeyboardInterrupt
            return insert(conn, table, *args)

        def stop_during_ingest() -> None:
            with mock.patch.object(invocations, "insert_if_absent", stop_after_contents):
                with self.assertRaises(KeyboardInterrupt):
                    self._ingest(_event())

        for name, first_run, rows_after_first in (
            ("contents の直後", stop_during_ingest, (0, 0)),
            ("llm_invocations の直後", lambda: self._ingest(_event()), (1, 1)),
        ):
            with self.subTest(name):
                self._new_db()
                first_run()
                self.assertEqual(
                    (len(self._rows("contents")), len(self._rows("llm_invocations"))),
                    rows_after_first,
                )

                self._ingest(_event())
                self._evaluate(_judge_result())

                for table in ("contents", "llm_invocations", "evaluations"):
                    self.assertEqual(len(self._rows(table)), 1, table)

    def test_p5_rerun_after_evaluation_changes_nothing(self) -> None:
        self._ingest(_event())
        self._evaluate(_judge_result())
        rows_after_first = self._rows()

        self._ingest(_event())
        second = self._evaluate(_judge_result())

        self.assertEqual(second.evaluated, 0)
        self.assertEqual(len(rows_after_first), 1)
        self.assertEqual(self._rows(), rows_after_first)


if __name__ == "__main__":
    unittest.main()
