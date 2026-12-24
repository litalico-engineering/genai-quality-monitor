"""Judge の結果1件をスコアにする計算のテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の7節のケース。期待値も7節の表の値を直接書く。
評価の行・エラーの件数・J9（Judge の結果そのものが無い）は、評価を保存する PR で確かめる。
"""

from __future__ import annotations

import unittest
from datetime import datetime
from typing import Any

from genai_quality_monitor.core.errors import ScoringError, ScoringErrorKind
from genai_quality_monitor.core.models import (
    ProductScoringConfig,
    QcJudgement,
    RawJudgeResult,
    ScoredJudgement,
    ScoreResult,
)
from genai_quality_monitor.core.scoring import score_one

TRACE_ID = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"
QC_IDS = ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")


def _raw(
    *,
    missing: str | None = None,
    output_format: str = "ternary",
    default: Any = "OK",
    **labels: Any,
) -> RawJudgeResult:
    """断りの無い QC は default。違うラベルは QC_01="warning" のように渡す。"""
    by_qc = dict.fromkeys(QC_IDS, default) | {
        name.replace("_", "-"): label for name, label in labels.items()
    }
    return RawJudgeResult(
        trace_id=TRACE_ID,
        evaluated_at_utc=datetime.fromisoformat("2026-12-24T01:00:00+00:00"),
        output_format=output_format,
        judge_model_id="judge-model-v1",
        judge_prompt_version="judge-prompt-v2",
        qc_results={
            qc_id: QcJudgement(label=label)
            for qc_id, label in by_qc.items()
            if qc_id != missing
        },
    )


def _config(
    *,
    excluded: str | None = None,
    weights: dict[str, float] | None = None,
    five_level: dict[str, float] | None = None,
) -> ProductScoringConfig:
    """断りが無ければ、全 QC を算出対象、重みを 1.0 にする。"""
    return ProductScoringConfig(
        config_version="scoring-v3",
        normalization={
            "ternary": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
            "five_level": {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0}
            | (five_level or {}),
        },
        eligible={qc_id: qc_id != excluded for qc_id in QC_IDS},
        weights=dict.fromkeys(QC_IDS, 1.0) | (weights or {}),
    )


class ScoreOneTest(unittest.TestCase):
    def _score(
        self, raw: RawJudgeResult, config: ProductScoringConfig
    ) -> ScoredJudgement:
        outcome = score_one(raw, config)
        assert isinstance(outcome, ScoredJudgement), outcome
        return outcome

    # J1〜J5・J10・J11・J13：スコアの計算
    def test_j1_all_ok_is_full_score(self) -> None:
        # スコア以外の項目も、ここで一緒に確かめる
        self.assertEqual(
            self._score(_raw(), _config()),
            ScoredJudgement(
                trace_id=TRACE_ID,
                config_version="scoring-v3",
                result=ScoreResult(
                    adjusted_score=4.0,
                    flat_score=4.0,
                    hard_gate_triggered=False,
                    adjusted_score_unclamped=4.0,
                    flat_score_unclamped=4.0,
                ),
                qc_scores=dict.fromkeys(QC_IDS, 4.0),
                qc_eligible=dict.fromkeys(QC_IDS, True),
            ),
        )

    def test_j2_one_warning_is_deducted(self) -> None:
        scored = self._score(_raw(QC_01="warning"), _config())

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=2.0,
                flat_score=2.0,
                hard_gate_triggered=False,
                adjusted_score_unclamped=2.0,
                flat_score_unclamped=2.0,
            ),
        )
        self.assertEqual(
            scored.qc_scores,
            {"QC-01": 2.0, "QC-02": 4.0, "QC-03": 4.0, "QC-04": 4.0, "QC-05": 4.0},
        )

    def test_j3_weight_changes_only_adjusted_score(self) -> None:
        scored = self._score(_raw(QC_01="warning"), _config(weights={"QC-01": 0.5}))

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=3.0,
                flat_score=2.0,
                hard_gate_triggered=False,
                adjusted_score_unclamped=3.0,
                flat_score_unclamped=2.0,
            ),
        )

    def test_j4_score_stopped_at_zero_is_not_hard_gate(self) -> None:
        scored = self._score(
            _raw(QC_01="warning", QC_02="warning", QC_03="warning"), _config()
        )

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=0.0,
                flat_score=0.0,
                hard_gate_triggered=False,
                adjusted_score_unclamped=-2.0,
                flat_score_unclamped=-2.0,
            ),
        )

    def test_j5_critical_triggers_hard_gate(self) -> None:
        scored = self._score(_raw(QC_01="critical"), _config())

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=0.0,
                flat_score=0.0,
                hard_gate_triggered=True,
                adjusted_score_unclamped=None,
                flat_score_unclamped=None,
            ),
        )

    def test_j10_five_level_numeric_labels_are_scored(self) -> None:
        scored = self._score(
            _raw(output_format="five_level", default=5, QC_01=4),
            _config(),
        )

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=3.5,
                flat_score=3.5,
                hard_gate_triggered=False,
                adjusted_score_unclamped=3.5,
                flat_score_unclamped=3.5,
            ),
        )

    def test_j13_point_of_label_comes_from_config(self) -> None:
        scored = self._score(
            _raw(output_format="five_level", default=5, QC_01=4),
            _config(five_level={"4": 2.0}),
        )

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=2.0,
                flat_score=2.0,
                hard_gate_triggered=False,
                adjusted_score_unclamped=2.0,
                flat_score_unclamped=2.0,
            ),
        )

    def test_j11_decimal_weight_has_no_float_error(self) -> None:
        # float で計算すると 1.7999999999999998 になる。誤差を許す比較にしない
        scored = self._score(_raw(QC_01="warning"), _config(weights={"QC-01": 1.1}))

        self.assertEqual(
            scored.result,
            ScoreResult(
                adjusted_score=1.8,
                flat_score=2.0,
                hard_gate_triggered=False,
                adjusted_score_unclamped=1.8,
                flat_score_unclamped=2.0,
            ),
        )

    # J6〜J8：外した QC と、スコアにできない結果
    def test_j6_excluded_qc_is_kept_as_null_and_not_scored(self) -> None:
        for name, raw in (
            ("結果に無い", _raw(missing="QC-01")),
            ("critical で入っている", _raw(QC_01="critical")),
        ):
            with self.subTest(name):
                scored = self._score(raw, _config(excluded="QC-01"))

                self.assertEqual(
                    scored.result,
                    ScoreResult(
                        adjusted_score=4.0,
                        flat_score=4.0,
                        hard_gate_triggered=False,
                        adjusted_score_unclamped=4.0,
                        flat_score_unclamped=4.0,
                    ),
                )
                self.assertEqual(
                    scored.qc_scores, dict.fromkeys(QC_IDS, 4.0) | {"QC-01": None}
                )
                self.assertEqual(
                    scored.qc_eligible, dict.fromkeys(QC_IDS, True) | {"QC-01": False}
                )

    def test_j7_missing_eligible_qc_is_error(self) -> None:
        self.assertEqual(
            score_one(_raw(missing="QC-05"), _config()),
            ScoringError(ScoringErrorKind.MISSING_QC, TRACE_ID, "QC-05"),
        )

    def test_j8_unreadable_label_is_error(self) -> None:
        # null は「QC が無い」（J7）ではなく、読めないラベルとして扱う
        for output_format, default, label in (
            ("ternary", "OK", "unknown"),
            ("ternary", "OK", "ok"),
            ("ternary", "OK", None),
            ("five_level", 5, 0),
            ("five_level", 5, 6),
        ):
            with self.subTest(output_format=output_format, label=label):
                raw = _raw(output_format=output_format, default=default, QC_01=label)
                self.assertEqual(
                    score_one(raw, _config()),
                    ScoringError(ScoringErrorKind.UNKNOWN_LABEL, TRACE_ID, "QC-01"),
                )

    def test_j12_label_of_another_format_is_error(self) -> None:
        self.assertEqual(
            score_one(
                _raw(output_format="five_level", default=5, QC_01="OK"), _config()
            ),
            ScoringError(ScoringErrorKind.UNKNOWN_LABEL, TRACE_ID, "QC-01"),
        )


if __name__ == "__main__":
    unittest.main()
