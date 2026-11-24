from __future__ import annotations

from typing import Protocol, Sequence

from ..core.models import Alert


class Notifier(Protocol):
    """品質劣化アラートの通知。"""

    def notify(self, alerts: Sequence[Alert]) -> None:
        """アラートを通知する。空なら何もしない。"""
        ...
