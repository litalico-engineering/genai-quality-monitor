"""コアの単体テストで共通に使う前提（フィクスチャ）。

docs/test/unit_test_conversion_config.md 3章「共通の前提」の YAML-S・YAML-S5・YAML-D。
前提は値で定義する。
"""

from __future__ import annotations

from typing import Any

QC_IDS = ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")


# --- YAML の中身（cli が読み込んだ後の dict）-----------------------------------


def yaml_s() -> dict[str, Any]:
    """YAML-S（三値）。呼ぶたびに新しい dict を返すので、ケースの中で書き換えてよい。"""
    return {
        "config_version": "v1",
        "judge_output_format": "ternary",
        "normalization": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
        "defaults": {
            "eligible": {qc: True for qc in QC_IDS},
            "weights": {qc: 1.0 for qc in QC_IDS},
        },
        "products": {
            "product_a": {"eligible": {"QC-04": False}, "weights": {"QC-03": 2.0}},
        },
    }


def yaml_s5() -> dict[str, Any]:
    """YAML-S5（五段階）。マッピングのキーは YAML の整数。"""
    raw = yaml_s()
    raw["judge_output_format"] = "five_level"
    raw["normalization"] = {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}
    return raw


def yaml_d() -> dict[str, Any]:
    """YAML-D（異常検知 Config）。"""
    return {
        "floor": 3.2,
        "gradual_threshold": -0.3,
        "sudden_threshold": -0.3,
        "hard_gate_rate_threshold": 0.03,
        "degrade_threshold": -0.3,
        "window_days": 7,
        "benchmark_report_days": 90,
        "pool_retention_days": 90,
        "retention_years": 1,
        "timezone": "Asia/Tokyo",
    }
