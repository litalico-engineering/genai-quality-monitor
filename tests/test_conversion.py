"""resolve_product_config・normalize・decide_eligibility・decide_weights の単体テスト。

ケースは docs/test/unit_test_conversion_config.md の 5-3（RP）・5-4（NM）・5-5（DE・DW）・5-5b（IM）。
共通の前提（ScoringConfig-S・Config-A/B/B5/K・Raw-B）は tests/core_fixtures.py にある。
その値が検証・合成の出力と同じであることは 5-3b（CF）で確かめる。
"""

from __future__ import annotations

import unittest

from genai_quality_monitor.core.config_validation import validate_scoring_config
from genai_quality_monitor.core.conversion import (
    decide_eligibility,
    decide_weights,
    normalize,
    resolve_product_config,
)
from genai_quality_monitor.core.errors import ScoringError
from genai_quality_monitor.core.models import ProductScoringConfig, QcOverride

from .core_fixtures import (
    CONFIG_A,
    CONFIG_B,
    CONFIG_B5,
    CONFIG_K,
    QC_IDS,
    TERNARY,
    TRACE_ID,
    format_mismatch,
    labels_b,
    labels_b5,
    raw,
    scoring_config_s,
    unknown_label,
    unknown_qc,
    yaml_s,
    yaml_s5,
)


# --- 5-3b. 共通の前提と、検証・合成の出力のつながり ----------------------------


class FixtureConsistencyTest(unittest.TestCase):
    """値で定義した共通の前提が、YAML-S・YAML-S5 を検証・合成した結果と同じであることを確かめる（CF）。

    validate_scoring_config が GREEN でないと通らない（Stacked PR は config_validation → conversion の順）。
    """

    def test_cf01_validated_yaml_s_equals_scoring_config_s(self) -> None:
        self.assertEqual(validate_scoring_config(yaml_s()), scoring_config_s())

    def test_cf02_resolved_yaml_s_equals_config_a_and_b(self) -> None:
        validated = validate_scoring_config(yaml_s())
        self.assertEqual(resolve_product_config(validated, "product_a"), CONFIG_A)
        self.assertEqual(resolve_product_config(validated, "product_b"), CONFIG_B)

    def test_cf03_resolved_yaml_s5_equals_config_b5(self) -> None:
        self.assertEqual(
            resolve_product_config(validate_scoring_config(yaml_s5()), "product_b"), CONFIG_B5
        )


# --- 5-3. resolve_product_config ----------------------------------------------


class ResolveProductConfigTest(unittest.TestCase):
    def test_rp01_product_without_override_uses_defaults(self) -> None:
        config = resolve_product_config(scoring_config_s(), "product_b")
        self.assertEqual(dict(config.eligible), {qc: True for qc in QC_IDS})
        self.assertEqual(dict(config.weights), {qc: 1.0 for qc in QC_IDS})

    def test_rp02_override_eligibility_applies_only_to_written_qc(self) -> None:
        config = resolve_product_config(scoring_config_s(), "product_a")
        self.assertEqual(dict(config.eligible), {qc: qc != "QC-04" for qc in QC_IDS})

    def test_rp03_override_weight_applies_only_to_written_qc(self) -> None:
        config = resolve_product_config(scoring_config_s(), "product_a")
        self.assertEqual(
            dict(config.weights), {qc: 2.0 if qc == "QC-03" else 1.0 for qc in QC_IDS}
        )

    def test_rp04_override_does_not_leak_into_other_products(self) -> None:
        scoring = scoring_config_s()
        resolve_product_config(scoring, "product_a")
        config_b = resolve_product_config(scoring, "product_b")
        self.assertEqual(config_b.weights["QC-03"], 1.0)
        self.assertIs(config_b.eligible["QC-04"], True)

    def test_rp05_normalization_and_config_version_are_shared(self) -> None:
        scoring = scoring_config_s()
        config_a = resolve_product_config(scoring, "product_a")
        config_b = resolve_product_config(scoring, "product_b")
        self.assertEqual(dict(config_a.normalization), TERNARY)
        self.assertEqual(dict(config_b.normalization), TERNARY)
        self.assertEqual(config_a.config_version, "v1")
        self.assertEqual(config_b.config_version, "v1")

    def test_rp06_product_id_is_set(self) -> None:
        self.assertEqual(resolve_product_config(scoring_config_s(), "product_a").product_id, "product_a")

    def test_rp07_misspelled_override_does_not_apply_case_sensitively(self) -> None:
        scoring = scoring_config_s(
            {"Product_A": QcOverride(eligible={"QC-04": False}, weights={"QC-03": 2.0})}
        )
        config = resolve_product_config(scoring, "product_a")
        self.assertEqual(dict(config.eligible), {qc: True for qc in QC_IDS})
        self.assertEqual(dict(config.weights), {qc: 1.0 for qc in QC_IDS})


# --- 5-4. normalize -----------------------------------------------------------


class NormalizeSuccessTest(unittest.TestCase):
    def test_nm01_ternary_labels_follow_mapping(self) -> None:
        result = normalize(raw(labels_b({"QC-02": "warning", "QC-03": "critical"})), CONFIG_B)
        self.assertEqual(
            dict(result), {"QC-01": 4.0, "QC-02": 2.0, "QC-03": 0.0, "QC-04": 4.0, "QC-05": 4.0}
        )

    def test_nm02_five_level_labels_follow_mapping(self) -> None:
        result = normalize(
            raw(labels_b5({"QC-01": 4, "QC-02": 1}), output_format="five_level"), CONFIG_B5
        )
        self.assertEqual(
            dict(result), {"QC-01": 3.0, "QC-02": 0.0, "QC-03": 4.0, "QC-04": 4.0, "QC-05": 4.0}
        )

    def test_nm03_five_level_integer_label_is_scored(self) -> None:
        result = normalize(raw(labels_b5({"QC-01": 5}), output_format="five_level"), CONFIG_B5)
        self.assertEqual(result["QC-01"], 4.0)

    def test_nm04_five_level_string_label_gives_same_score(self) -> None:
        result = normalize(raw(labels_b5({"QC-01": "5"}), output_format="five_level"), CONFIG_B5)
        self.assertEqual(result["QC-01"], 4.0)

    def test_nm05_missing_qc_key_becomes_none(self) -> None:
        result = normalize(raw(labels_b(drop=("QC-05",))), CONFIG_B)
        self.assertEqual(
            dict(result), {"QC-01": 4.0, "QC-02": 4.0, "QC-03": 4.0, "QC-04": 4.0, "QC-05": None}
        )

    def test_nm06_null_qc_value_becomes_none(self) -> None:
        result = normalize(raw(labels_b({"QC-05": None})), CONFIG_B)
        self.assertEqual(
            dict(result), {"QC-01": 4.0, "QC-02": 4.0, "QC-03": 4.0, "QC-04": 4.0, "QC-05": None}
        )

    def test_nm07_result_has_every_config_qc(self) -> None:
        result = normalize(raw({"QC-01": "OK", "QC-02": "OK"}), CONFIG_B)
        self.assertEqual(
            dict(result), {"QC-01": 4.0, "QC-02": 4.0, "QC-03": None, "QC-04": None, "QC-05": None}
        )

    def test_nm08_ineligible_qc_is_also_scored(self) -> None:
        result = normalize(raw(labels_b({"QC-04": "warning"}), product_id="product_a"), CONFIG_A)
        self.assertEqual(result["QC-04"], 2.0)

    def test_nm22_every_five_level_label_follows_mapping(self) -> None:
        result = normalize(
            raw({"QC-01": 1, "QC-02": 2, "QC-03": 3, "QC-04": 4, "QC-05": 5}, output_format="five_level"),
            CONFIG_B5,
        )
        self.assertEqual(
            dict(result), {"QC-01": 0.0, "QC-02": 1.0, "QC-03": 2.0, "QC-04": 3.0, "QC-05": 4.0}
        )


class NormalizeFormatAndQcErrorTest(unittest.TestCase):
    def test_nm09_format_mismatch(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b(), output_format="five_level"), CONFIG_B),
            format_mismatch("five_level", "ternary"),
        )

    def test_nm10_format_is_checked_before_unknown_qc(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-06": "OK"}), output_format="five_level"), CONFIG_B),
            format_mismatch("five_level", "ternary"),
        )

    def test_nm11_unknown_qc(self) -> None:
        self.assertEqual(normalize(raw(labels_b({"QC-06": "OK"})), CONFIG_B), unknown_qc("QC-06"))

    def test_nm12_first_unknown_qc_in_id_order_is_returned(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-07": "OK", "QC-06": "OK"})), CONFIG_B), unknown_qc("QC-06")
        )

    def test_nm13_unknown_qc_is_checked_before_labels(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-01": "good", "QC-06": "OK"})), CONFIG_B), unknown_qc("QC-06")
        )

    def test_nm21_unknown_qc_with_null_value_is_still_unknown(self) -> None:
        self.assertEqual(normalize(raw(labels_b({"QC-06": None})), CONFIG_B), unknown_qc("QC-06"))

    def test_nm24_unknown_qc_order_is_string_order(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-2": "OK", "QC-10": "OK"})), CONFIG_B), unknown_qc("QC-10")
        )


class NormalizeLabelErrorTest(unittest.TestCase):
    def test_nm14_unknown_label(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-01": "good"})), CONFIG_B),
            unknown_label("QC-01", "good", "ternary"),
        )

    def test_nm15_first_unknown_label_in_id_order_is_returned(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-04": "bad", "QC-02": "good"})), CONFIG_B),
            unknown_label("QC-02", "good", "ternary"),
        )

    def test_nm16_labels_are_case_sensitive(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b({"QC-01": "ok"})), CONFIG_B),
            unknown_label("QC-01", "ok", "ternary"),
        )

    def test_nm26_labels_with_surrounding_spaces_are_unknown_label(self) -> None:
        for label in ("OK ", " OK"):
            with self.subTest(label=label):
                self.assertEqual(
                    normalize(raw(labels_b({"QC-01": label})), CONFIG_B),
                    unknown_label("QC-01", label, "ternary"),
                )

    def test_nm17_five_level_above_range_is_unknown_label(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b5({"QC-01": 6}), output_format="five_level"), CONFIG_B5),
            unknown_label("QC-01", "6", "five_level"),
        )

    def test_nm18_float_label_5_0_is_not_5(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b5({"QC-01": 5.0}), output_format="five_level"), CONFIG_B5),
            unknown_label("QC-01", "5.0", "five_level"),
        )

    def test_nm19_boolean_label_is_unknown_label(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b5({"QC-01": True}), output_format="five_level"), CONFIG_B5),
            unknown_label("QC-01", "True", "five_level"),
        )

    def test_nm20_error_carries_trace_id(self) -> None:
        result = normalize(raw(labels_b({"QC-01": "good"})), CONFIG_B)
        self.assertIsInstance(result, ScoringError)
        self.assertEqual(result.trace_id, TRACE_ID)

    def test_nm23_five_level_below_range_is_unknown_label(self) -> None:
        self.assertEqual(
            normalize(raw(labels_b5({"QC-01": 0}), output_format="five_level"), CONFIG_B5),
            unknown_label("QC-01", "0", "five_level"),
        )

    def test_nm25_label_check_order_is_string_order(self) -> None:
        self.assertEqual(
            normalize(raw({"QC-2": "good", "QC-10": "bad"}), CONFIG_K),
            unknown_label("QC-10", "bad", "ternary"),
        )


# --- 5-5. decide_eligibility・decide_weights ----------------------------------


class DecideEligibilityAndWeightsTest(unittest.TestCase):
    def test_de01_returns_every_qc_eligibility(self) -> None:
        self.assertEqual(
            dict(decide_eligibility(CONFIG_A)), {qc: qc != "QC-04" for qc in QC_IDS}
        )

    def test_dw01_returns_every_qc_weight(self) -> None:
        self.assertEqual(
            dict(decide_weights(CONFIG_A)), {qc: 2.0 if qc == "QC-03" else 1.0 for qc in QC_IDS}
        )


# --- 5-5b. 書き換えられないこと ------------------------------------------------


class ImmutabilityTest(unittest.TestCase):
    def test_im01_product_config_mappings_cannot_be_rewritten(self) -> None:
        config = resolve_product_config(scoring_config_s(), "product_a")
        for name, key, value in (
            ("normalization", "OK", 0.0),
            ("eligible", "QC-04", True),
            ("weights", "QC-03", 1.0),
        ):
            with self.subTest(field=name):
                mapping = getattr(config, name)
                with self.assertRaises(TypeError):
                    mapping[key] = value  # type: ignore[index]
                with self.assertRaises(TypeError):
                    del mapping[key]  # type: ignore[attr-defined]

    def test_im02_product_config_does_not_follow_later_changes_to_source(self) -> None:
        normalization = dict(TERNARY)
        eligible = {qc: True for qc in QC_IDS}
        weights = {qc: 1.0 for qc in QC_IDS}
        config = ProductScoringConfig(
            product_id="product_b",
            config_version="v1",
            judge_output_format="ternary",
            normalization=normalization,
            qc_ids=QC_IDS,
            eligible=eligible,
            weights=weights,
        )
        normalization["OK"] = 0.0
        eligible["QC-01"] = False
        weights["QC-01"] = 9.0
        self.assertEqual(config, CONFIG_B)

    def test_im03_resolving_does_not_change_scoring_config(self) -> None:
        source = scoring_config_s()
        resolve_product_config(source, "product_a")
        self.assertEqual(source, scoring_config_s())

    def test_im04_returned_mappings_cannot_be_rewritten(self) -> None:
        normalized = normalize(raw(labels_b({})), CONFIG_B)
        assert not isinstance(normalized, ScoringError)
        for name, mapping, key, value in (
            ("normalize", normalized, "QC-01", 0.0),
            ("decide_eligibility", decide_eligibility(CONFIG_A), "QC-04", True),
            ("decide_weights", decide_weights(CONFIG_A), "QC-03", 1.0),
        ):
            with self.subTest(function=name):
                with self.assertRaises(TypeError):
                    mapping[key] = value  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
