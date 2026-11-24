from __future__ import annotations

from typing import Iterator, Protocol, Sequence

from ..core.models import RawEvent, RejectedEvent


class EventSource(Protocol):
    """生イベント（llm_invocation / feedback / judge_result）の読み込み口。"""

    def read(self, event_type: str | None = None) -> Iterator[RawEvent]:
        """イベントを順に返す。event_type を指定するとその種別だけ返す。"""
        ...

    @property
    def rejected(self) -> Sequence[RejectedEvent]:
        """直近の read で読めなかったイベント（本番の DLQ 相当）。"""
        ...
