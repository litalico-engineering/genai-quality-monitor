from __future__ import annotations

from typing import Protocol

from ..core.models import BenchmarkPoolEntry


class BenchmarkRepository(Protocol):
    """ベンチマーク用DB（直近プール）。取り込みで基準スコアを貯める。"""

    def save_pool_entry(self, entry: BenchmarkPoolEntry) -> bool:
        """保存して True。同じ trace_id が既にあれば保存せず False。"""
        ...
