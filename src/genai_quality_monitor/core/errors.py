"""コアのエラーの型（設計 3-15）。"""

from __future__ import annotations

from dataclasses import dataclass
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
