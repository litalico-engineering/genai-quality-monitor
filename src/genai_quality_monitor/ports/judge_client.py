from __future__ import annotations

from typing import Protocol

from ..core.models import JudgeRequest, RawJudgeResult


class JudgeUnavailableError(RuntimeError):
    """Judge から評価を得られなかった。"""


class JudgeClient(Protocol):
    """ベンチマーク対象コンテンツを Judge に送り、生評価を得る。"""

    def evaluate(self, request: JudgeRequest) -> RawJudgeResult:
        """評価できなければ JudgeUnavailableError を送出する。"""
        ...
