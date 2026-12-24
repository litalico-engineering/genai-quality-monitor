"""Judge の結果1件をスコアにする計算のテスト。

ID は docs/notes/dev-policy-2026-12-late/test-cases.md の7節のケース。期待値も7節の表の値を直接書く。
評価の行・エラーの件数・J9（Judge の結果そのものが無い）は、評価を保存する PR で確かめる。
"""

from __future__ import annotations

import unittest
from collections.abc import Collection
from dataclasses import replace
from datetime import datetime
from typing import Any

from genai_quality_monitor.core.errors import (
    ScoringError,
    ScoringErrorKind,
    ScoringProblem,
)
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
    excluded: Collection[str] = (),
    weights: dict[str, float] | None = None,
    five_level: dict[str, float] | None = None,
) -> ProductScoringConfig:
    """断りが無ければ、全 QC を算出対象にし、重みは書かない（1.0 になる）。"""
    return ProductScoringConfig(
        config_version="scoring-v3",
        normalization={
            "ternary": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
            "five_level": {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0}
            | (five_level or {}),
        },
        weights=weights or {},
        excluded=frozenset(excluded),
    )


def _error(*problems: tuple[ScoringErrorKind, str | None]) -> ScoringError:
    return ScoringError(TRACE_ID, tuple(ScoringProblem(*p) for p in problems))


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

    # J14・J15：どの QC を見るかは、Judge の結果で決まる
    def test_j14_qc_not_in_config_is_scored(self) -> None:
        scored = self._score(_raw(QC_06="warning"), _config())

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
        self.assertEqual(scored.qc_scores, dict.fromkeys(QC_IDS, 4.0) | {"QC-06": 2.0})
        self.assertEqual(scored.qc_eligible, dict.fromkeys((*QC_IDS, "QC-06"), True))

    def test_j15_qc_not_in_result_is_not_scored(self) -> None:
        scored = self._score(_raw(missing="QC-05"), _config())

        self.assertEqual((scored.result.adjusted_score, scored.result.flat_score), (4.0, 4.0))
        self.assertEqual(scored.qc_scores, dict.fromkeys(QC_IDS[:4], 4.0))
        self.assertEqual(scored.qc_eligible, dict.fromkeys(QC_IDS[:4], True))

    # J6・J8・J12・J16：外した QC と、スコアにできない結果
    def test_j6_excluded_qc_is_kept_as_null_and_not_scored(self) -> None:
        for label in ("critical", "unknown"):
            with self.subTest(label=label):
                scored = self._score(_raw(QC_01=label), _config(excluded={"QC-01"}))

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

    def test_j16_no_eligible_qc_is_error(self) -> None:
        empty = replace(_raw(), qc_results={})
        for name, raw, config in (
            ("結果に QC が無い", empty, _config()),
            ("全部外した", _raw(default="critical"), _config(excluded=set(QC_IDS))),
        ):
            with self.subTest(name):
                self.assertEqual(
                    score_one(raw, config),
                    _error((ScoringErrorKind.NO_ELIGIBLE_QC, None)),
                )

    def test_j8_unreadable_label_is_error(self) -> None:
        # null も、読めないラベルとして扱う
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
                    _error((ScoringErrorKind.UNKNOWN_LABEL, "QC-01")),
                )

    def test_j12_label_of_another_format_is_error(self) -> None:
        self.assertEqual(
            score_one(
                _raw(output_format="five_level", default=5, QC_01="OK"), _config()
            ),
            _error((ScoringErrorKind.UNKNOWN_LABEL, "QC-01")),
        )

    def test_j17_all_problems_are_listed(self) -> None:
        self.assertEqual(
            score_one(_raw(QC_01="unknown", QC_03=None), _config()),
            _error(
                (ScoringErrorKind.UNKNOWN_LABEL, "QC-01"),
                (ScoringErrorKind.UNKNOWN_LABEL, "QC-03"),
            ),
        )


if __name__ == "__main__":
    unittest.main()
