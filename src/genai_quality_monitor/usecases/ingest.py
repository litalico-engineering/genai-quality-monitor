"""契約検証を通った行を保存し、件数を数える。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from ..adapters.contract_validator import EventLine
from ..adapters.sqlite.invocations import save_llm_invocation


@dataclass(frozen=True)
class IngestResult:
    """渡した行は、3つのうち1つにだけ数える。"""

    saved: int
    duplicates: int
    not_saved: int  # 人間フィードバック。保存の実装がまだ無いので、黙って捨てずに数える


def ingest(conn: sqlite3.Connection, lines: Iterable[EventLine]) -> IngestResult:
    saved = duplicates = not_saved = 0
    for line in lines:
        if line.payload["event_type"] != "llm_invocation":
            not_saved += 1
        elif save_llm_invocation(conn, line.payload):
            saved += 1
        else:
            duplicates += 1
    return IngestResult(saved, duplicates, not_saved)
