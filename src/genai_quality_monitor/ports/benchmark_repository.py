from __future__ import annotations

from datetime import date
from typing import Protocol, Sequence

from ..core.models import BenchmarkPoolEntry, BenchmarkRunResult


class BenchmarkRepository(Protocol):
    """ベンチマーク用DB（直近プール）と回帰実行結果。"""

    def save_pool_entry(self, entry: BenchmarkPoolEntry) -> bool:
        """保存して True。同じ trace_id が既にあれば保存せず False。"""
        ...

    def sample_pool(
        self,
        limit: int,
        product_id: str | None = None,
        since: date | None = None,
    ) -> Sequence[BenchmarkPoolEntry]:
        """回帰テスト用に抽出する。新しい日付順・trace_id 順で決定論的に返す。"""
        ...

    def purge_before(self, cutoff: date) -> int:
        """target_date_jst が cutoff より前のエントリを削除し、削除件数を返す。"""
        ...

    def save_run_result(self, result: BenchmarkRunResult) -> None: ...

    def list_run_results(self, run_id: str) -> Sequence[BenchmarkRunResult]: ...
