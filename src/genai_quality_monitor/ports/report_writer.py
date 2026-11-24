from __future__ import annotations

from typing import Protocol, Sequence

from ..core.models import Report


class ReportWriter(Protocol):
    """レポート・ダッシュボード用データの出力。"""

    def write(self, report: Report) -> Sequence[str]:
        """出力し、出力先の識別子（ファイルパスや URL）を返す。"""
        ...
