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

    def list_run_results_between(self, first: date, last: date, product_id: str) -> Sequence[BenchmarkRunResult]:
        """実行日時の JST の日付が first〜last（両端を含む）で、そのプロダクトの回帰結果（F6）。

        実行日時・trace_id の順で返す。日次レポートの回帰の欄に使う（D-11・D-96）。
        """
        ...
