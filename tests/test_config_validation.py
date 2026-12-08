"""validate_scoring_config・validate_detection_config の単体テスト。

ケースは docs/test/unit_test_conversion_config.md の 5-1（VS）・5-2（VD）。
入力は YAML を読み込んだ後の中身（dict）。共通の前提（YAML-S・YAML-S5・YAML-D）から
1か所だけ変えて作る。ConfigError は problems を (path, reason) の組で完全一致で比べる。
"""

from __future__ import annotations

import unittest
from typing import Any, Callable

from genai_quality_monitor.core.config_validation import (
    validate_detection_config,
    validate_scoring_config,
)
from genai_quality_monitor.core.errors import ConfigError
from genai_quality_monitor.core.models import DetectionConfig, QcOverride, ScoringConfig

from .core_fixtures import QC_IDS, yaml_d, yaml_s, yaml_s5

NAN = float("nan")
INF = float("inf")


class ConfigErrorAssertions(unittest.TestCase):
    def assertProblems(
        self,
        validate: Callable[[dict[str, Any]], object],
        raw: dict[str, Any],
        expected: list[tuple[str, str]],
    ) -> ConfigError:
        with self.assertRaises(ConfigError) as cm:
            validate(raw)
        self.assertEqual([(p.path, p.reason) for p in cm.exception.problems], expected)
        return cm.exception


# --- 5-1. validate_scoring_config ---------------------------------------------


class ValidateScoringConfigNormalTest(ConfigErrorAssertions):
    def test_vs01_valid_ternary_config_becomes_scoring_config(self) -> None:
        config = validate_scoring_config(yaml_s())
        self.assertIsInstance(config, ScoringConfig)
        self.assertEqual(config.config_version, "v1")
        self.assertEqual(config.judge_output_format, "ternary")
        self.assertEqual(config.qc_ids, QC_IDS)
        self.assertEqual(dict(config.normalization), {"OK": 4.0, "warning": 2.0, "critical": 0.0})
        self.assertEqual(
            dict(config.product_overrides),
            {"product_a": QcOverride(eligible={"QC-04": False}, weights={"QC-03": 2.0})},
        )

    def test_vs02_five_level_integer_keys_become_strings(self) -> None:
        config = validate_scoring_config(yaml_s5())
        self.assertEqual(
            dict(config.normalization), {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0}
        )

    def test_vs03_qc_ids_come_from_defaults_eligible_keys(self) -> None:
        self.assertEqual(validate_scoring_config(yaml_s()).qc_ids, QC_IDS)

    def test_vs27_config_without_products_passes(self) -> None:
        raw = yaml_s()
        del raw["products"]
        self.assertEqual(dict(validate_scoring_config(raw).product_overrides), {})

    def test_vs30_integer_mapping_value_becomes_float(self) -> None:
        raw = yaml_s()
        raw["normalization"]["OK"] = 4
        value = validate_scoring_config(raw).normalization["OK"]
        self.assertEqual(value, 4.0)
        self.assertIs(type(value), float)

    def test_vs31_integer_weight_becomes_float(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = 2
        value = validate_scoring_config(raw).default_weights["QC-01"]
        self.assertEqual(value, 2.0)
        self.assertIs(type(value), float)

    def test_vs47_misspelled_product_override_is_not_an_error(self) -> None:
        raw = yaml_s()
        raw["products"] = {"Product_A": raw["products"].pop("product_a")}
        config = validate_scoring_config(raw)
        self.assertEqual(list(config.product_overrides), ["Product_A"])


class ValidateScoringConfigKeysTest(ConfigErrorAssertions):
    def test_vs04_empty_config_version_is_rejected(self) -> None:
        raw = yaml_s()
        raw["config_version"] = ""
        self.assertProblems(validate_scoring_config, raw, [("config_version", "空にはできません")])

    def test_vs05_unknown_format_is_rejected_without_checking_mapping_keys(self) -> None:
        raw = yaml_s()
        raw["judge_output_format"] = "binary"
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("judge_output_format", "ternary か five_level を指定してください（値: 'binary'）")],
        )

    def test_vs06_missing_ternary_label_is_rejected(self) -> None:
        raw = yaml_s()
        del raw["normalization"]["critical"]
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("normalization", "ternary のラベルと一致しません（足りない: critical, 余分: なし）")],
        )

    def test_vs07_extra_ternary_label_is_rejected(self) -> None:
        raw = yaml_s()
        raw["normalization"]["good"] = 3.0
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("normalization", "ternary のラベルと一致しません（足りない: なし, 余分: good）")],
        )

    def test_vs08_five_level_with_ternary_labels_is_rejected(self) -> None:
        raw = yaml_s()
        raw["judge_output_format"] = "five_level"
        self.assertProblems(
            validate_scoring_config,
            raw,
            [(
                "normalization",
                "five_level のラベルと一致しません（足りない: 1, 2, 3, 4, 5, 余分: OK, critical, warning）",
            )],
        )

    def test_vs28_missing_config_version_key_is_rejected(self) -> None:
        raw = yaml_s()
        del raw["config_version"]
        self.assertProblems(validate_scoring_config, raw, [("config_version", "必須の項目がありません")])

    def test_vs29_missing_normalization_key_is_rejected(self) -> None:
        raw = yaml_s()
        del raw["normalization"]
        self.assertProblems(validate_scoring_config, raw, [("normalization", "必須の項目がありません")])

    def test_vs37_missing_defaults_weights_key_is_rejected(self) -> None:
        raw = yaml_s()
        del raw["defaults"]["weights"]
        self.assertProblems(validate_scoring_config, raw, [("defaults.weights", "必須の項目がありません")])

    def test_vs50_empty_defaults_reports_missing_eligible_and_weights(self) -> None:
        raw = yaml_s()
        raw["defaults"] = {}
        del raw["products"]
        self.assertProblems(
            validate_scoring_config,
            raw,
            [
                ("defaults.eligible", "必須の項目がありません"),
                ("defaults.weights", "必須の項目がありません"),
            ],
        )

    def test_vs51_non_string_format_is_rejected_without_crashing(self) -> None:
        raw = yaml_s()
        raw["judge_output_format"] = ["ternary"]
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("judge_output_format", "ternary か five_level を指定してください（値: ['ternary']）")],
        )


class ValidateScoringConfigMappingValueTest(ConfigErrorAssertions):
    def test_vs09_mapping_upper_bound_4_0_passes(self) -> None:
        raw = yaml_s()
        raw["normalization"]["OK"] = 4.0
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)

    def test_vs10_mapping_above_4_0_is_rejected(self) -> None:
        raw = yaml_s()
        raw["normalization"]["OK"] = 4.1
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.OK", "0.0〜4.0 で指定してください（値: 4.1）")]
        )

    def test_vs11_mapping_lower_bound_0_0_passes(self) -> None:
        raw = yaml_s()
        raw["normalization"]["critical"] = 0.0
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)

    def test_vs12_mapping_below_0_0_is_rejected(self) -> None:
        raw = yaml_s()
        raw["normalization"]["critical"] = -0.1
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("normalization.critical", "0.0〜4.0 で指定してください（値: -0.1）")],
        )

    def test_vs13_mapping_with_one_decimal_passes(self) -> None:
        raw = yaml_s()
        raw["normalization"]["warning"] = 2.1
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)

    def test_vs14_mapping_with_two_decimals_is_rejected(self) -> None:
        raw = yaml_s()
        raw["normalization"]["warning"] = 2.05
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("normalization.warning", "小数第1位までで指定してください（値: 2.05）")],
        )

    def test_vs32_boolean_mapping_value_is_rejected(self) -> None:
        raw = yaml_s()
        raw["normalization"]["OK"] = True
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.OK", "数を指定してください（値: True）")]
        )

    def test_vs41_out_of_range_with_two_decimals_reports_range_only(self) -> None:
        raw = yaml_s()
        raw["normalization"]["OK"] = 4.15
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.OK", "0.0〜4.0 で指定してください（値: 4.15）")]
        )

    def test_vs43_string_mapping_value_reports_number_only_with_quotes(self) -> None:
        raw = yaml_s()
        raw["normalization"]["OK"] = "high"
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.OK", "数を指定してください（値: 'high'）")]
        )

    def test_vs44_five_level_mapping_above_4_0_is_rejected(self) -> None:
        raw = yaml_s5()
        raw["normalization"][5] = 4.1
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.5", "0.0〜4.0 で指定してください（値: 4.1）")]
        )

    def test_vs45_five_level_mapping_below_0_0_is_rejected(self) -> None:
        raw = yaml_s5()
        raw["normalization"][1] = -0.1
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.1", "0.0〜4.0 で指定してください（値: -0.1）")]
        )

    def test_vs46_five_level_mapping_with_two_decimals_is_rejected(self) -> None:
        raw = yaml_s5()
        raw["normalization"][3] = 2.05
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("normalization.3", "小数第1位までで指定してください（値: 2.05）")],
        )

    def test_vs48_nan_mapping_value_is_rejected_as_not_a_number(self) -> None:
        raw = yaml_s()
        raw["normalization"]["warning"] = NAN
        self.assertProblems(
            validate_scoring_config, raw, [("normalization.warning", "数を指定してください（値: nan）")]
        )


class ValidateScoringConfigWeightTest(ConfigErrorAssertions):
    def test_vs15_qc_without_default_weight_is_rejected(self) -> None:
        raw = yaml_s()
        del raw["defaults"]["weights"]["QC-05"]
        self.assertProblems(
            validate_scoring_config, raw, [("defaults.weights.QC-05", "必須の項目がありません")]
        )

    def test_vs16_minimum_weight_0_1_passes(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = 0.1
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)

    def test_vs17_weight_0_0_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = 0.0
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.weights.QC-01", "正の数を指定してください（値: 0.0）")],
        )

    def test_vs18_negative_weight_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = -1.0
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.weights.QC-01", "正の数を指定してください（値: -1.0）")],
        )

    def test_vs19_weight_with_one_decimal_passes(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = 1.2
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)

    def test_vs20_weight_with_two_decimals_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = 1.25
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.weights.QC-01", "小数第1位までで指定してください（値: 1.25）")],
        )

    def test_vs33_boolean_weight_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = False
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.weights.QC-01", "数を指定してください（値: False）")],
        )

    def test_vs36_weight_for_qc_not_in_defaults_eligible_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-06"] = 1.0
        self.assertProblems(
            validate_scoring_config, raw, [("defaults.weights.QC-06", "defaults.eligible に無い QC です")]
        )

    def test_vs42_non_positive_weight_with_two_decimals_reports_positive_only(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = -0.15
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.weights.QC-01", "正の数を指定してください（値: -0.15）")],
        )

    def test_vs49_infinite_weight_is_rejected_as_not_a_number(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weights"]["QC-01"] = INF
        self.assertProblems(
            validate_scoring_config, raw, [("defaults.weights.QC-01", "数を指定してください（値: inf）")]
        )


class ValidateScoringConfigEligibilityAndOverrideTest(ConfigErrorAssertions):
    def test_vs21_unknown_qc_in_override_weights_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"]["product_a"]["weights"] = {"QC-06": 2.0}
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.product_a.weights.QC-06", "defaults.eligible に無い QC です")],
        )

    def test_vs22_unknown_qc_in_override_eligible_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"]["product_a"]["eligible"] = {"QC-06": False}
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.product_a.eligible.QC-06", "defaults.eligible に無い QC です")],
        )

    def test_vs23_override_minimum_weight_0_1_passes(self) -> None:
        raw = yaml_s()
        raw["products"]["product_a"]["weights"]["QC-03"] = 0.1
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)

    def test_vs24_override_weight_0_0_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"]["product_a"]["weights"]["QC-03"] = 0.0
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.product_a.weights.QC-03", "正の数を指定してください（値: 0.0）")],
        )

    def test_vs25_override_weight_with_two_decimals_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"]["product_a"]["weights"]["QC-03"] = 0.15
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.product_a.weights.QC-03", "小数第1位までで指定してください（値: 0.15）")],
        )

    def test_vs34_string_eligibility_flag_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["eligible"]["QC-01"] = "yes"
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.eligible.QC-01", "true か false を指定してください（値: 'yes'）")],
        )

    def test_vs35_integer_eligibility_flag_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["eligible"]["QC-01"] = 1
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.eligible.QC-01", "true か false を指定してください（値: 1）")],
        )

    def test_vs38_no_eligible_qc_in_defaults_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["eligible"] = {qc: False for qc in QC_IDS}
        del raw["products"]
        self.assertProblems(
            validate_scoring_config, raw, [("defaults.eligible", "算出対象の QC がありません")]
        )

    def test_vs39_product_with_no_eligible_qc_after_override_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"]["product_c"] = {"eligible": {qc: False for qc in QC_IDS}}
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.product_c.eligible", "算出対象の QC がありません")],
        )

    def test_vs40_product_with_one_eligible_qc_left_passes(self) -> None:
        raw = yaml_s()
        raw["products"]["product_c"] = {"eligible": {qc: False for qc in QC_IDS[:4]}}
        self.assertIsInstance(validate_scoring_config(raw), ScoringConfig)


class ValidateScoringConfigMultipleProblemsTest(ConfigErrorAssertions):
    def test_vs26_all_problems_are_collected_and_joined_in_path_order(self) -> None:
        raw = yaml_s()
        raw["config_version"] = ""
        raw["defaults"]["weights"]["QC-01"] = 0.0
        error = self.assertProblems(
            validate_scoring_config,
            raw,
            [
                ("config_version", "空にはできません"),
                ("defaults.weights.QC-01", "正の数を指定してください（値: 0.0）"),
            ],
        )
        self.assertEqual(
            str(error),
            "Config が不正です（2件）: config_version: 空にはできません"
            " / defaults.weights.QC-01: 正の数を指定してください（値: 0.0）",
        )


class ValidateScoringConfigItemNamesTest(ConfigErrorAssertions):
    """D-53: 名前が決まっている項目に、知らない名前があれば弾く。"""

    def test_vs52_unknown_top_level_item_is_rejected(self) -> None:
        raw = yaml_s()
        raw["product"] = raw.pop("products")
        self.assertProblems(validate_scoring_config, raw, [("product", "知らない項目です")])

    def test_vs53_unknown_item_under_defaults_is_rejected(self) -> None:
        raw = yaml_s()
        raw["defaults"]["weight"] = {"QC-01": 1.0}
        self.assertProblems(validate_scoring_config, raw, [("defaults.weight", "知らない項目です")])

    def test_vs54_unknown_item_under_override_is_rejected(self) -> None:
        raw = yaml_s()
        override = raw["products"]["product_a"]
        override["weight"] = override.pop("weights")
        self.assertProblems(
            validate_scoring_config, raw, [("products.product_a.weight", "知らない項目です")]
        )


class ValidateScoringConfigKeyTypesTest(ConfigErrorAssertions):
    """D-54: QC ID・ラベル・プロダクト名のキーは文字列だけ。"""

    def test_vs55_integer_qc_id_is_rejected_and_left_out_of_qc_ids(self) -> None:
        raw = yaml_s()
        raw["defaults"]["eligible"][1] = True
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("defaults.eligible.1", "キーは文字列で指定してください（値: 1）")],
        )

    def test_vs56_none_qc_id_in_override_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"]["product_a"]["eligible"][None] = False
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.product_a.eligible.None", "キーは文字列で指定してください（値: None）")],
        )

    def test_vs57_integer_product_name_is_rejected(self) -> None:
        raw = yaml_s()
        raw["products"][1] = {"weights": {"QC-01": 2.0}}
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("products.1", "キーは文字列で指定してください（値: 1）")],
        )

    def test_vs58_non_string_ternary_label_is_rejected(self) -> None:
        raw = yaml_s()
        raw["normalization"][True] = 3.0
        self.assertProblems(
            validate_scoring_config,
            raw,
            [("normalization.True", "キーは文字列で指定してください（値: True）")],
        )

    def test_vs59_five_level_labels_colliding_after_string_conversion_are_rejected(self) -> None:
        raw = yaml_s5()
        raw["normalization"]["5"] = 3.5
        self.assertProblems(
            validate_scoring_config, raw, [("normalization", "ラベルが重なっています（5）")]
        )


class ValidateScoringConfigShapeTest(ConfigErrorAssertions):
    def test_vs60_whole_config_that_is_not_a_mapping_is_rejected_once(self) -> None:
        """D-55: YAML が空なら None になる。途中で落ちずに1件だけ弾く。"""
        self.assertProblems(
            validate_scoring_config,
            None,  # type: ignore[arg-type]
            [("（ファイル全体）", "キーと値の組で指定してください（値: None）")],
        )

    def test_vs61_validated_mappings_cannot_be_rewritten(self) -> None:
        """D-56: 検証を通った Config の対応表は書き換えられない。"""
        config = validate_scoring_config(yaml_s())
        override = config.product_overrides["product_a"]
        targets: list[tuple[str, Any, Any]] = [
            ("normalization", config.normalization, "OK"),
            ("default_eligible", config.default_eligible, "QC-01"),
            ("default_weights", config.default_weights, "QC-01"),
            ("product_overrides", config.product_overrides, "product_a"),
            ("product_overrides.product_a.weights", override.weights, "QC-03"),
        ]
        for name, mapping, key in targets:
            with self.subTest(name), self.assertRaises(TypeError):
                mapping[key] = 0.0


# --- 5-2. validate_detection_config -------------------------------------------


class ValidateDetectionConfigNormalTest(ConfigErrorAssertions):
    def test_vd01_valid_detection_config_becomes_detection_config(self) -> None:
        self.assertEqual(
            validate_detection_config(yaml_d()),
            DetectionConfig(
                floor=3.2,
                gradual_threshold=-0.3,
                sudden_threshold=-0.3,
                hard_gate_rate_threshold=0.03,
                degrade_threshold=-0.3,
                window_days=7,
                benchmark_report_days=90,
                pool_retention_days=90,
                retention_years=1,
                timezone="Asia/Tokyo",
            ),
        )

    def test_vd26_integer_threshold_becomes_float(self) -> None:
        raw = yaml_d()
        raw["floor"] = 3
        floor = validate_detection_config(raw).floor
        self.assertEqual(floor, 3.0)
        self.assertIs(type(floor), float)


class DetectionConfigCase(ConfigErrorAssertions):
    """YAML-D の1か所だけを変えて検証するヘルパー。テストは持たない。"""

    def _passes(self, key: str, value: Any) -> DetectionConfig:
        raw = yaml_d()
        raw[key] = value
        config = validate_detection_config(raw)
        self.assertIsInstance(config, DetectionConfig)
        return config

    def _rejected(self, key: str, value: Any, reason: str) -> None:
        raw = yaml_d()
        raw[key] = value
        self.assertProblems(validate_detection_config, raw, [(key, reason)])


class ValidateDetectionConfigThresholdTest(DetectionConfigCase):
    def test_vd02_floor_lower_bound_0_0_passes(self) -> None:
        self._passes("floor", 0.0)

    def test_vd03_floor_below_0_0_is_rejected(self) -> None:
        self._rejected("floor", -0.1, "0.0〜4.0 で指定してください（値: -0.1）")

    def test_vd04_floor_upper_bound_4_0_passes(self) -> None:
        self._passes("floor", 4.0)

    def test_vd05_floor_above_4_0_is_rejected(self) -> None:
        self._rejected("floor", 4.1, "0.0〜4.0 で指定してください（値: 4.1）")

    def test_vd06_diff_threshold_0_passes(self) -> None:
        self._passes("gradual_threshold", 0.0)

    def test_vd07_positive_gradual_threshold_is_rejected(self) -> None:
        self._rejected("gradual_threshold", 0.1, "0 以下で指定してください（値: 0.1）")

    def test_vd08_positive_sudden_threshold_is_rejected(self) -> None:
        self._rejected("sudden_threshold", 0.1, "0 以下で指定してください（値: 0.1）")

    def test_vd09_positive_degrade_threshold_is_rejected(self) -> None:
        self._rejected("degrade_threshold", 0.1, "0 以下で指定してください（値: 0.1）")

    def test_vd10_rate_threshold_lower_bound_0_passes(self) -> None:
        self._passes("hard_gate_rate_threshold", 0.0)

    def test_vd11_rate_threshold_below_0_is_rejected(self) -> None:
        self._rejected("hard_gate_rate_threshold", -0.01, "0〜1 で指定してください（値: -0.01）")

    def test_vd12_rate_threshold_upper_bound_1_passes(self) -> None:
        self._passes("hard_gate_rate_threshold", 1.0)

    def test_vd13_rate_threshold_above_1_is_rejected(self) -> None:
        self._rejected("hard_gate_rate_threshold", 1.01, "0〜1 で指定してください（値: 1.01）")

    def test_vd21_threshold_with_two_decimals_passes(self) -> None:
        self.assertEqual(self._passes("floor", 3.25).floor, 3.25)

    def test_vd22_threshold_with_three_decimals_is_rejected(self) -> None:
        self._rejected("floor", 3.255, "小数第2位までで指定してください（値: 3.255）")

    def test_vd23_rate_threshold_with_three_decimals_is_rejected(self) -> None:
        self._rejected(
            "hard_gate_rate_threshold", 0.025, "小数第2位までで指定してください（値: 0.025）"
        )

    def test_vd27_boolean_threshold_is_rejected(self) -> None:
        self._rejected("floor", True, "数を指定してください（値: True）")

    def test_vd29_out_of_range_with_three_decimals_reports_range_only(self) -> None:
        self._rejected("floor", 4.155, "0.0〜4.0 で指定してください（値: 4.155）")

    def test_vd30_integer_percent_rate_threshold_passes(self) -> None:
        self.assertEqual(
            self._passes("hard_gate_rate_threshold", 0.02).hard_gate_rate_threshold, 0.02
        )

    def test_vd31_nan_threshold_is_rejected_as_not_a_number(self) -> None:
        self._rejected("gradual_threshold", NAN, "数を指定してください（値: nan）")


class ValidateDetectionConfigDaysAndOthersTest(DetectionConfigCase):
    def test_vd14_window_days_lower_bound_1_passes(self) -> None:
        self._passes("window_days", 1)

    def test_vd15_window_days_0_is_rejected(self) -> None:
        self._rejected("window_days", 0, "1〜90 の整数で指定してください（値: 0）")

    def test_vd16_non_integer_window_days_is_rejected(self) -> None:
        self._rejected("window_days", 7.5, "1〜90 の整数で指定してください（値: 7.5）")

    def test_vd17_benchmark_report_days_0_is_rejected(self) -> None:
        self._rejected("benchmark_report_days", 0, "1〜365 の整数で指定してください（値: 0）")

    def test_vd18_pool_retention_days_0_is_rejected(self) -> None:
        self._rejected("pool_retention_days", 0, "1〜365 の整数で指定してください（値: 0）")

    def test_vd19_retention_years_0_is_rejected(self) -> None:
        self._rejected("retention_years", 0, "1〜10 の整数で指定してください（値: 0）")

    def test_vd20_timezone_other_than_asia_tokyo_is_rejected(self) -> None:
        self._rejected("timezone", "UTC", "Asia/Tokyo だけ指定できます（値: 'UTC'）")

    def test_vd24_missing_required_key_is_rejected(self) -> None:
        raw = yaml_d()
        del raw["floor"]
        self.assertProblems(validate_detection_config, raw, [("floor", "必須の項目がありません")])

    def test_vd25_non_integer_retention_years_is_rejected(self) -> None:
        self._rejected("retention_years", 1.5, "1〜10 の整数で指定してください（値: 1.5）")

    def test_vd28_boolean_window_days_is_rejected(self) -> None:
        self._rejected("window_days", True, "数を指定してください（値: True）")


class ValidateDetectionConfigUpperBoundsTest(DetectionConfigCase):
    """D-57: 日数・年数の上限。"""

    def test_vd32_window_days_upper_bound_90_passes(self) -> None:
        self.assertEqual(self._passes("window_days", 90).window_days, 90)

    def test_vd33_window_days_above_90_is_rejected(self) -> None:
        self._rejected("window_days", 91, "1〜90 の整数で指定してください（値: 91）")

    def test_vd34_benchmark_report_days_upper_bound_365_passes(self) -> None:
        self.assertEqual(
            self._passes("benchmark_report_days", 365).benchmark_report_days, 365
        )

    def test_vd35_benchmark_report_days_above_365_is_rejected(self) -> None:
        self._rejected(
            "benchmark_report_days", 366, "1〜365 の整数で指定してください（値: 366）"
        )

    def test_vd36_pool_retention_days_above_365_is_rejected(self) -> None:
        self._rejected(
            "pool_retention_days", 366, "1〜365 の整数で指定してください（値: 366）"
        )

    def test_vd37_retention_years_upper_bound_10_passes(self) -> None:
        self.assertEqual(self._passes("retention_years", 10).retention_years, 10)

    def test_vd38_retention_years_above_10_is_rejected(self) -> None:
        self._rejected("retention_years", 11, "1〜10 の整数で指定してください（値: 11）")


class ValidateDetectionConfigShapeTest(ConfigErrorAssertions):
    def test_vd39_unknown_item_is_rejected(self) -> None:
        """D-53: 10項目のほかの名前（打ち間違い）は弾く。"""
        raw = yaml_d()
        raw["flor"] = 3.2
        self.assertProblems(validate_detection_config, raw, [("flor", "知らない項目です")])

    def test_vd40_whole_config_that_is_not_a_mapping_is_rejected_once(self) -> None:
        """D-55: 途中で落ちずに1件だけ弾く。"""
        self.assertProblems(
            validate_detection_config,
            None,  # type: ignore[arg-type]
            [("（ファイル全体）", "キーと値の組で指定してください（値: None）")],
        )


if __name__ == "__main__":
    unittest.main()
