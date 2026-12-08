"""score_one の成功時の値の形とエラーの経路、評価軸（QC）の追加の単体テスト。

ケースは docs/test/unit_test_conversion_config.md の 5-5b のうち IM-05・IM-06、5-6（SE）・5-7（AX: DoD-1-b）。
AX は「Config の検証から1件スコア化まで通して」確かめるケースなので、
Config-B6・Config-B6e は検証の関数と resolve_product_config を通して作る。
"""

from __future__ import annotations

import unittest
from typing import Any

from genai_quality_monitor.core.config_validation import validate_scoring_config
from genai_quality_monitor.core.conversion import normalize, resolve_product_config
from genai_quality_monitor.core.errors import (
    CoreInputError,
    CoreInputErrorCode,
    ScoringError,
    ScoringErrorKind,
)
from genai_quality_monitor.core.models import ProductScoringConfig, ScoredJudgement, ScoreResult
from genai_quality_monitor.core.scoring import score_one

from .core_fixtures import (
    CONFIG_A,
    CONFIG_B,
    CONFIG_K,
    CONFIG_N,
    QC_IDS,
    TRACE_ID,
    format_mismatch,
    labels_b,
    missing_qc,
    raw,
    scoring_error,
    unknown_label,
)
from .test_scoring import ScoreResultAssertions


# --- 5-6. score_one: 成功時の値の形とエラーの経路 -----------------------------


class ScoreOneSuccessShapeTest(ScoreResultAssertions):
    def test_se01_success_returns_scored_judgement_with_every_qc(self) -> None:
        scored = self.assertScored(
            score_one(raw(labels_b({"QC-02": "warning"})), CONFIG_B), 2.0, 2.0, False, 2.0, 2.0
        )
        self.assertEqual(scored.trace_id, TRACE_ID)
        self.assertEqual(scored.product_id, "product_b")
        self.assertEqual(scored.config_version, "v1")
        self.assertEqual(dict(scored.qc_scores), {qc: 2.0 if qc == "QC-02" else 4.0 for qc in QC_IDS})
        self.assertEqual(dict(scored.qc_eligible), {qc: True for qc in QC_IDS})

    def test_se02_product_override_weight_reaches_calculation(self) -> None:
        scored = self.assertScored(
            score_one(raw(labels_b({"QC-03": "warning"}), product_id="product_a"), CONFIG_A),
            0.0, 2.0, False, 0.0, 2.0,
        )
        self.assertIs(scored.qc_eligible["QC-04"], False)

    def test_se03_missing_ineligible_qc_still_succeeds(self) -> None:
        scored = self.assertScored(
            score_one(raw(labels_b(drop=("QC-04",)), product_id="product_a"), CONFIG_A),
            4.0, 4.0, False, 4.0, 4.0,
        )
        self.assertIsNone(scored.qc_scores["QC-04"])


class ScoreOneScoringErrorTest(unittest.TestCase):
    def test_se04_missing_eligible_qc_is_missing_qc(self) -> None:
        self.assertEqual(score_one(raw(labels_b(drop=("QC-03",))), CONFIG_B), missing_qc("QC-03"))

    def test_se05_null_eligible_qc_is_missing_qc(self) -> None:
        self.assertEqual(score_one(raw(labels_b({"QC-03": None})), CONFIG_B), missing_qc("QC-03"))

    def test_se06_first_missing_qc_in_id_order_is_returned(self) -> None:
        self.assertEqual(
            score_one(raw(labels_b(drop=("QC-05", "QC-02"))), CONFIG_B), missing_qc("QC-02")
        )

    def test_se07_no_eligible_qc(self) -> None:
        self.assertEqual(
            score_one(raw(labels_b(), product_id="product_c"), CONFIG_N),
            scoring_error(
                ScoringErrorKind.NO_ELIGIBLE_QC, None, "算出対象の QC がありません（product_id: product_c）"
            ),
        )

    def test_se08_normalize_error_comes_before_eligibility_check(self) -> None:
        self.assertEqual(
            score_one(raw(labels_b({"QC-01": "good"}), product_id="product_c"), CONFIG_N),
            unknown_label("QC-01", "good", "ternary"),
        )

    def test_se09_normalize_error_is_returned_with_trace_id(self) -> None:
        self.assertEqual(
            score_one(raw(labels_b(), output_format="five_level"), CONFIG_B),
            format_mismatch("five_level", "ternary"),
        )

    def test_se12_missing_qc_order_is_string_order(self) -> None:
        self.assertEqual(score_one(raw({}), CONFIG_K), missing_qc("QC-10"))


class ScoreOneProductMismatchTest(unittest.TestCase):
    MESSAGE = "product_id が Config と一致しません（生評価: product_b, Config: product_a）"

    def test_se10_product_mismatch_raises_core_input_error(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            score_one(raw(labels_b()), CONFIG_A)
        error = cm.exception
        self.assertIsInstance(error, ValueError)
        self.assertEqual(error.code, CoreInputErrorCode.PRODUCT_MISMATCH)
        self.assertEqual(error.expected, "product_a")
        self.assertEqual(error.actual, "product_b")
        self.assertEqual(str(error), self.MESSAGE)

    def test_se11_product_mismatch_is_found_before_normalize_error(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            score_one(raw(labels_b(), output_format="five_level"), CONFIG_A)
        self.assertEqual(cm.exception.code, CoreInputErrorCode.PRODUCT_MISMATCH)
        self.assertEqual(str(cm.exception), self.MESSAGE)


# --- 5-5b. 書き換えられないこと（ScoredJudgement: D-63）-----------------------


class ScoredJudgementImmutabilityTest(unittest.TestCase):
    def test_im05_scored_judgement_mappings_cannot_be_rewritten(self) -> None:
        scored = score_one(raw(labels_b(drop=("QC-04",)), product_id="product_a"), CONFIG_A)
        assert isinstance(scored, ScoredJudgement)
        for name, key, value in (("qc_scores", "QC-01", 0.0), ("qc_eligible", "QC-04", True)):
            with self.subTest(field=name):
                mapping = getattr(scored, name)
                with self.assertRaises(TypeError):
                    mapping[key] = value  # type: ignore[index]
                with self.assertRaises(TypeError):
                    del mapping[key]  # type: ignore[attr-defined]

    def test_im06_scored_judgement_does_not_follow_later_changes_to_source(self) -> None:
        qc_scores: dict[str, float | None] = {"QC-01": 4.0, "QC-02": None}
        qc_eligible = {"QC-01": True, "QC-02": False}
        scored = ScoredJudgement(
            trace_id=TRACE_ID,
            product_id="product_b",
            config_version="v1",
            result=ScoreResult(4.0, 4.0, False, 4.0, 4.0),
            qc_scores=qc_scores,
            qc_eligible=qc_eligible,
        )
        qc_scores["QC-01"] = 0.0
        qc_eligible["QC-02"] = True
        self.assertEqual(dict(scored.qc_scores), {"QC-01": 4.0, "QC-02": None})
        self.assertEqual(dict(scored.qc_eligible), {"QC-01": True, "QC-02": False})

# --- 5-7. 評価軸（QC）の追加: DoD-1-b -----------------------------------------


def yaml_s6(*, qc06_eligible: bool = False, config_version: str = "v1.1") -> dict[str, Any]:
    """YAML-S6（QC-06 を算出対象外で足した版）。qc06_eligible=True で YAML-S6e。"""
    qc_ids = QC_IDS + ("QC-06",)
    return {
        "config_version": config_version,
        "judge_output_format": "ternary",
        "normalization": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
        "defaults": {
            "eligible": {qc: True for qc in QC_IDS} | {"QC-06": qc06_eligible},
            "weights": {qc: 1.0 for qc in qc_ids},
        },
        "products": {
            "product_a": {"eligible": {"QC-04": False}, "weights": {"QC-03": 2.0}},
        },
    }


def config_b6() -> ProductScoringConfig:
    return resolve_product_config(validate_scoring_config(yaml_s6()), "product_b")


def config_b6e() -> ProductScoringConfig:
    raw_yaml = yaml_s6(qc06_eligible=True, config_version="v1.2")
    return resolve_product_config(validate_scoring_config(raw_yaml), "product_b")


class QcAdditionTest(ScoreResultAssertions):
    def test_ax01_config_with_added_qc_passes_validation(self) -> None:
        self.assertEqual(validate_scoring_config(yaml_s6()).qc_ids, QC_IDS + ("QC-06",))

    def test_ax02_added_qc_reaches_every_product_and_overrides_remain(self) -> None:
        config = resolve_product_config(validate_scoring_config(yaml_s6()), "product_a")
        self.assertIs(config.eligible["QC-06"], False)
        self.assertEqual(config.weights["QC-06"], 1.0)
        self.assertIs(config.eligible["QC-04"], False)
        self.assertEqual(config.weights["QC-03"], 2.0)

    def test_ax03_raw_before_addition_normalizes_with_none_for_new_qc(self) -> None:
        result = normalize(raw(labels_b()), config_b6())
        self.assertNotIsInstance(result, ScoringError)
        self.assertEqual(dict(result), {qc: 4.0 for qc in QC_IDS} | {"QC-06": None})

    def test_ax04_ineligible_new_qc_lets_old_raw_score(self) -> None:
        scored = self.assertScored(score_one(raw(labels_b()), config_b6()), 4.0, 4.0, False, 4.0, 4.0)
        self.assertEqual(scored.config_version, "v1.1")
        self.assertIsNone(scored.qc_scores["QC-06"])
        self.assertIs(scored.qc_eligible["QC-06"], False)

    def test_ax05_eligible_new_qc_makes_old_raw_missing_qc(self) -> None:
        self.assertEqual(score_one(raw(labels_b()), config_b6e()), missing_qc("QC-06"))

    def test_ax06_ineligible_new_qc_zero_has_no_effect_but_score_is_kept(self) -> None:
        scored = self.assertScored(
            score_one(raw(labels_b({"QC-06": "critical"})), config_b6()), 4.0, 4.0, False, 4.0, 4.0
        )
        self.assertEqual(scored.qc_scores["QC-06"], 0.0)

    def test_ax07_eligible_new_qc_affects_adjusted_and_flat(self) -> None:
        self.assertScored(
            score_one(raw(labels_b({"QC-06": "warning"})), config_b6e()), 2.0, 2.0, False, 2.0, 2.0
        )

    def test_ax08_adding_ineligible_qc_keeps_existing_score(self) -> None:
        scored = self.assertScored(
            score_one(raw(labels_b({"QC-02": "warning"})), config_b6()), 2.0, 2.0, False, 2.0, 2.0
        )
        self.assertIsInstance(scored, ScoredJudgement)
        self.assertEqual(scored.config_version, "v1.1")


if __name__ == "__main__":
    unittest.main()
