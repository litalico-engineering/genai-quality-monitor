"""Config の検証（設計 3-4）。YAML を読むのは cli。ここは読み込んだ中身を検証して型にする。

反したものは全部 problems に集め、path の昇順に並べてから ConfigError を投げる（3-15）。
1つの値には1件だけ: 数か → 範囲 → 小数の桁数 の順に確かめ、最初に反した規則を記録する（D-25 U2）。
"""

from __future__ import annotations

import math
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Callable, Mapping

from .errors import ConfigError, ConfigProblem
from .models import DetectionConfig, QcOverride, ScoringConfig

WHOLE_FILE = "（ファイル全体）"  # Config 全体を指す path（D-57）
REQUIRED = "必須の項目がありません"
NOT_A_MAPPING = "キーと値の組で指定してください（値: {value!r}）"
NOT_A_STRING = "文字列で指定してください（値: {value!r}）"
NOT_A_NUMBER = "数を指定してください（値: {value!r}）"
UNKNOWN_ITEM = "知らない項目です"
NOT_A_STRING_KEY = "キーは文字列で指定してください（値: {value!r}）"
DUPLICATE_LABELS = "ラベルが重なっています（{labels}）"
UNKNOWN_QC = "defaults.eligible に無い QC です"
NO_ELIGIBLE_QC = "算出対象の QC がありません"

FORMAT_LABELS: dict[str, frozenset[str]] = {
    "ternary": frozenset({"OK", "warning", "critical"}),
    "five_level": frozenset({"1", "2", "3", "4", "5"}),
}
# 五段階のラベルだけは、YAML の整数キー（5: 4.0）を文字列にそろえて受け付ける（VS-02・D-56）。
FIVE_LEVEL_INT_LABELS = frozenset({1, 2, 3, 4, 5})

# 名前が決まっている項目（D-55）。プロダクト名・QC ID・ラベルは名前が決まっていない。
SCORING_ITEMS = frozenset({"config_version", "judge_output_format", "normalization", "defaults", "products"})
QC_SETTING_ITEMS = frozenset({"eligible", "weights"})  # defaults と products.<id> の下

# 値を確かめる関数。問題が無ければ None、あれば reason を返す。
Check = Callable[[float], str | None]


def _check_whole(raw: Any) -> None:
    """Config 全体が対応表でなければ、その1件だけで止める（YAML が空なら None: D-57）。"""
    if not isinstance(raw, Mapping):
        raise ConfigError([ConfigProblem(WHOLE_FILE, NOT_A_MAPPING.format(value=raw))])


def _unknown_items(problems: _Problems, values: Mapping[Any, Any], parent: str, known: frozenset[str]) -> None:
    """名前が決まっている項目に、知らない名前があれば記録する（打ち間違いを黙って通さない: D-55）。"""
    for key in values:
        if key not in known:
            problems.add(f"{parent}.{key}" if parent else str(key), UNKNOWN_ITEM)


def _string_keys(problems: _Problems, values: Mapping[Any, Any], parent: str) -> dict[str, Any]:
    """文字列のキーだけを残す。文字列でないキーは記録して外す（str() にそろえると None が
    "None" という QC になり、1 と "1" がぶつかって片方が黙って消えるため: D-56）。"""
    kept: dict[str, Any] = {}
    for key, value in values.items():
        if isinstance(key, str):
            kept[key] = value
        else:
            problems.add(f"{parent}.{key}", NOT_A_STRING_KEY.format(value=key))
    return kept


class _Problems:
    def __init__(self) -> None:
        self._items: list[ConfigProblem] = []

    def add(self, path: str, reason: str) -> None:
        self._items.append(ConfigProblem(path, reason))

    def raise_if_any(self) -> None:
        if self._items:
            raise ConfigError(sorted(self._items, key=lambda p: p.path))


def _is_number(value: Any) -> bool:
    """bool と有限でない数は数として受け付けない（D-47）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def _decimals(value: float) -> int:
    exponent = Decimal(str(value)).as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _number(problems: _Problems, path: str, value: Any, *checks: Check) -> float | None:
    """数か → 渡した順の規則、を確かめ、最初に反したものだけを記録する。通れば float にして返す。"""
    if not _is_number(value):
        problems.add(path, NOT_A_NUMBER.format(value=value))
        return None
    for check in checks:
        reason = check(value)
        if reason is not None:
            problems.add(path, reason)
            return None
    return float(value)


def _at_most_decimals(places: int, label: str) -> Check:
    def check(value: float) -> str | None:
        if _decimals(value) > places:
            return f"小数第{label}位までで指定してください（値: {value!r}）"
        return None

    return check


def _in_range(low: float, high: float, label: str) -> Check:
    def check(value: float) -> str | None:
        if not low <= value <= high:
            return f"{label} で指定してください（値: {value!r}）"
        return None

    return check


def _positive(value: float) -> str | None:
    return None if value > 0 else f"正の数を指定してください（値: {value!r}）"


def _not_positive(value: float) -> str | None:
    return None if value <= 0 else f"0 以下で指定してください（値: {value!r}）"


_MAPPING_VALUE = (_in_range(0.0, 4.0, "0.0〜4.0"), _at_most_decimals(1, "1"))
_WEIGHT = (_positive, _at_most_decimals(1, "1"))


def _mapping(problems: _Problems, raw: Mapping[str, Any], key: str, path: str) -> Mapping[Any, Any] | None:
    if key not in raw:
        problems.add(path, REQUIRED)
        return None
    value = raw[key]
    if not isinstance(value, Mapping):
        problems.add(path, NOT_A_MAPPING.format(value=value))
        return None
    return value


def _optional_mapping(problems: _Problems, raw: Mapping[str, Any], key: str, path: str) -> Mapping[Any, Any]:
    if key not in raw:
        return {}
    return _mapping(problems, raw, key, path) or {}


def _flags(problems: _Problems, values: Mapping[str, Any], path: str) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    for qc_id, flag in values.items():
        if isinstance(flag, bool):
            flags[qc_id] = flag
        else:
            problems.add(f"{path}.{qc_id}", f"true か false を指定してください（値: {flag!r}）")
    return flags


def _weights(problems: _Problems, values: Mapping[str, Any], path: str, qc_ids: tuple[str, ...]) -> dict[str, float]:
    weights: dict[str, float] = {}
    for qc_id, weight in values.items():
        qc_path = f"{path}.{qc_id}"
        if qc_id not in qc_ids:
            problems.add(qc_path, UNKNOWN_QC)
            continue
        number = _number(problems, qc_path, weight, *_WEIGHT)
        if number is not None:
            weights[qc_id] = number
    return weights


def _unknown_qcs(problems: _Problems, values: Mapping[str, Any], path: str, qc_ids: tuple[str, ...]) -> dict[str, Any]:
    """qc_ids に無い QC を記録し、残りを返す。"""
    known: dict[str, Any] = {}
    for qc_id, value in values.items():
        if qc_id in qc_ids:
            known[qc_id] = value
        else:
            problems.add(f"{path}.{qc_id}", UNKNOWN_QC)
    return known


def _config_version(problems: _Problems, raw: Mapping[str, Any]) -> str:
    if "config_version" not in raw:
        problems.add("config_version", REQUIRED)
        return ""
    value = raw["config_version"]
    if not isinstance(value, str):
        problems.add("config_version", NOT_A_STRING.format(value=value))
        return ""
    if not value:
        problems.add("config_version", "空にはできません")
    return value


def _judge_output_format(problems: _Problems, raw: Mapping[str, Any]) -> str | None:
    """形式が分かれば返す。不明なら None（マッピングのキーは確かめない: D-25 U1）。"""
    if "judge_output_format" not in raw:
        problems.add("judge_output_format", REQUIRED)
        return None
    value = raw["judge_output_format"]
    # リストなどハッシュできない値で `in` が TypeError にならないよう、先に文字列か確かめる。
    if not isinstance(value, str) or value not in FORMAT_LABELS:
        problems.add("judge_output_format", f"ternary か five_level を指定してください（値: {value!r}）")
        return None
    return value


def _labels(problems: _Problems, values: Mapping[Any, Any], fmt: str | None) -> dict[str, Any]:
    """ラベルのキーを文字列にそろえる。形式が不明ならキーは確かめずに str() にする（D-25 U1）。"""
    if fmt is None:
        return {str(label): value for label, value in values.items()}
    labels: dict[str, Any] = {}
    duplicates: set[str] = set()
    for label, value in values.items():
        # bool は int の仲間なので type で比べる（True を "1" にしない）。
        if fmt == "five_level" and type(label) is int and label in FIVE_LEVEL_INT_LABELS:
            label = str(label)
        elif not isinstance(label, str):
            problems.add(f"normalization.{label}", NOT_A_STRING_KEY.format(value=label))
            continue
        if label in labels:
            duplicates.add(label)
        labels[label] = value
    if duplicates:
        problems.add("normalization", DUPLICATE_LABELS.format(labels=", ".join(sorted(duplicates))))
    return labels


def _normalization(problems: _Problems, raw: Mapping[str, Any], fmt: str | None) -> dict[str, float]:
    values = _mapping(problems, raw, "normalization", "normalization")
    if values is None:
        return {}
    labeled = _labels(problems, values, fmt)
    if fmt is not None:
        labels = set(labeled)
        expected = FORMAT_LABELS[fmt]
        if labels != expected:
            missing = ", ".join(sorted(expected - labels)) or "なし"
            extra = ", ".join(sorted(labels - expected)) or "なし"
            problems.add("normalization", f"{fmt} のラベルと一致しません（足りない: {missing}, 余分: {extra}）")
    normalization: dict[str, float] = {}
    for label, value in labeled.items():
        number = _number(problems, f"normalization.{label}", value, *_MAPPING_VALUE)
        if number is not None:
            normalization[label] = number
    return normalization


def validate_scoring_config(raw: Mapping[str, Any]) -> ScoringConfig:
    """変換ステップ Config を検証し、ScoringConfig にする。不正なら ConfigError。"""
    _check_whole(raw)
    problems = _Problems()
    _unknown_items(problems, raw, "", SCORING_ITEMS)
    config_version = _config_version(problems, raw)
    fmt = _judge_output_format(problems, raw)
    normalization = _normalization(problems, raw, fmt)

    defaults = _mapping(problems, raw, "defaults", "defaults")
    qc_ids: tuple[str, ...] = ()
    default_eligible: dict[str, bool] = {}
    default_weights: dict[str, float] = {}
    # 無い・対応表でないときは報告済み。空の対応表 {} は読めているので中を確かめる。
    if defaults is not None:
        _unknown_items(problems, defaults, "defaults", QC_SETTING_ITEMS)
        eligible_raw = _mapping(problems, defaults, "eligible", "defaults.eligible")
        if eligible_raw is not None:
            eligible_values = _string_keys(problems, eligible_raw, "defaults.eligible")
            qc_ids = tuple(eligible_values)
            default_eligible = _flags(problems, eligible_values, "defaults.eligible")
            # フラグに誤りがあると算出対象の数が決まらないので、そのときは確かめない。
            if len(default_eligible) == len(qc_ids) and not any(default_eligible.values()):
                problems.add("defaults.eligible", NO_ELIGIBLE_QC)
        weights_raw = _mapping(problems, defaults, "weights", "defaults.weights")
        if weights_raw is not None and eligible_raw is not None:
            weights_values = _string_keys(problems, weights_raw, "defaults.weights")
            default_weights = _weights(problems, weights_values, "defaults.weights", qc_ids)
            for qc_id in qc_ids:
                if qc_id not in weights_values:
                    problems.add(f"defaults.weights.{qc_id}", REQUIRED)

    product_overrides: dict[str, QcOverride] = {}
    products_raw = _optional_mapping(problems, raw, "products", "products")
    for product_id, override_raw in _string_keys(problems, products_raw, "products").items():
        path = f"products.{product_id}"
        if not isinstance(override_raw, Mapping):
            problems.add(path, NOT_A_MAPPING.format(value=override_raw))
            continue
        _unknown_items(problems, override_raw, path, QC_SETTING_ITEMS)
        eligible_raw = _string_keys(
            problems, _optional_mapping(problems, override_raw, "eligible", f"{path}.eligible"), f"{path}.eligible"
        )
        known_eligible = _unknown_qcs(problems, eligible_raw, f"{path}.eligible", qc_ids)
        eligible = _flags(problems, known_eligible, f"{path}.eligible")
        weights_raw = _string_keys(
            problems, _optional_mapping(problems, override_raw, "weights", f"{path}.weights"), f"{path}.weights"
        )
        weights = _weights(problems, weights_raw, f"{path}.weights", qc_ids)
        product_overrides[product_id] = QcOverride(
            eligible=MappingProxyType(eligible), weights=MappingProxyType(weights)
        )
        # 上書きの無いプロダクトは既定値と同じなので、既定値の確かめで足りる。
        if eligible_raw and len(default_eligible) == len(qc_ids) and len(eligible) == len(known_eligible):
            merged = default_eligible | eligible
            if not any(merged.values()):
                problems.add(f"{path}.eligible", NO_ELIGIBLE_QC)

    problems.raise_if_any()
    assert fmt is not None  # 不明なら problems に入っている
    # 検証を通った値があとから変わらないよう、対応表は読むだけの形で返す（D-58）。
    return ScoringConfig(
        config_version=config_version,
        judge_output_format=fmt,
        normalization=MappingProxyType(normalization),
        qc_ids=qc_ids,
        default_eligible=MappingProxyType(default_eligible),
        default_weights=MappingProxyType(default_weights),
        product_overrides=MappingProxyType(product_overrides),
    )


_DETECTION_THRESHOLDS: dict[str, tuple[Check, ...]] = {
    "floor": (_in_range(0.0, 4.0, "0.0〜4.0"),),
    "gradual_threshold": (_not_positive,),
    "sudden_threshold": (_not_positive,),
    "hard_gate_rate_threshold": (_in_range(0.0, 1.0, "0〜1"),),
    "degrade_threshold": (_not_positive,),
}
# 日数・年数の上限。業務の意味で決め、日付の計算が桁あふれしないようにする（D-59）。
_DETECTION_DAYS: dict[str, int] = {
    "window_days": 90,
    "benchmark_report_days": 365,
    "pool_retention_days": 365,
    "retention_years": 10,
}
_TWO_DECIMALS = _at_most_decimals(2, "2")
DETECTION_ITEMS = frozenset(_DETECTION_THRESHOLDS) | frozenset(_DETECTION_DAYS) | {"timezone"}


def validate_detection_config(raw: Mapping[str, Any]) -> DetectionConfig:
    """異常検知 Config を検証し、DetectionConfig にする。不正なら ConfigError。"""
    _check_whole(raw)
    problems = _Problems()
    _unknown_items(problems, raw, "", DETECTION_ITEMS)
    values: dict[str, Any] = {}

    for key, checks in _DETECTION_THRESHOLDS.items():
        if key not in raw:
            problems.add(key, REQUIRED)
            continue
        values[key] = _number(problems, key, raw[key], *checks, _TWO_DECIMALS)

    for key, upper in _DETECTION_DAYS.items():
        if key not in raw:
            problems.add(key, REQUIRED)
            continue
        value = raw[key]
        if not _is_number(value):
            problems.add(key, NOT_A_NUMBER.format(value=value))
        elif not isinstance(value, int) or not 1 <= value <= upper:
            problems.add(key, f"1〜{upper} の整数で指定してください（値: {value!r}）")
        else:
            values[key] = value

    if "timezone" not in raw:
        problems.add("timezone", REQUIRED)
    elif raw["timezone"] != "Asia/Tokyo":
        problems.add("timezone", f"Asia/Tokyo だけ指定できます（値: {raw['timezone']!r}）")
    else:
        values["timezone"] = raw["timezone"]

    problems.raise_if_any()
    return DetectionConfig(**values)
