"""コアのエラーの型（設計 3-15）。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Iterable


@dataclass(frozen=True)
class ConfigProblem:
    path: str  # 例: "defaults.weights.QC-03"、"normalization.warning"、"floor"
    reason: str


class ConfigError(Exception):
    """Config の不正。反したものを全部 problems に入れて投げる（並びは呼び出し側が path の昇順にする）。"""

    def __init__(self, problems: Iterable[ConfigProblem]) -> None:
        self.problems: tuple[ConfigProblem, ...] = tuple(problems)
        joined = " / ".join(f"{p.path}: {p.reason}" for p in self.problems)
        super().__init__(f"Config が不正です（{len(self.problems)}件）: {joined}")


class ScoringErrorKind(StrEnum):
    FORMAT_MISMATCH = "format_mismatch"
    UNKNOWN_QC = "unknown_qc"
    UNKNOWN_LABEL = "unknown_label"
    MISSING_QC = "missing_qc"
    NO_ELIGIBLE_QC = "no_eligible_qc"


@dataclass(frozen=True)
class ScoringError:
    """1件スコア化の失敗。例外にせず値で返す（P4・D-10）。"""

    kind: ScoringErrorKind
    trace_id: str
    qc_id: str | None
    detail: str


class CoreInputErrorCode(StrEnum):
    PRODUCT_MISMATCH = "product_mismatch"
    MIXED_PRODUCTS = "mixed_products"
    TRACE_ID_MISMATCH = "trace_id_mismatch"
    KIND_CONTEXT_MISMATCH = "kind_context_mismatch"
    MIXED_RUN = "mixed_run"
    BASE_DATE_MISMATCH = "base_date_mismatch"
    OUT_OF_WINDOW = "out_of_window"
    NOT_A_DATE = "not_a_date"


class CoreInputError(ValueError):
    """呼び出し側の誤り（P5）。文言は起きる関数ごとに 3-15 で決まっているので、呼び出し側が渡す。"""

    def __init__(self, code: CoreInputErrorCode, expected: object, actual: object, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.expected = expected
        self.actual = actual
