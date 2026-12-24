"""契約検証を通った行を保存し、種類ごとに件数を数える。"""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from ..adapters.contract_validator import EventLine
from ..adapters.sqlite.feedbacks import save_feedback
from ..adapters.sqlite.invocations import save_llm_invocation


@dataclass(frozen=True)
class SaveCounts:
    saved: int
    duplicates: int


@dataclass(frozen=True)
class IngestResult:
    """渡した行は、どれか1つにだけ数える。"""

    invocations: SaveCounts
    feedbacks: SaveCounts


def ingest(conn: sqlite3.Connection, lines: Iterable[EventLine]) -> IngestResult:
    invocations: Counter[bool] = Counter()  # True は保存、False は重複
    feedbacks: Counter[bool] = Counter()
    for line in lines:
        if line.payload["event_type"] == "llm_invocation":
            invocations[save_llm_invocation(conn, line.payload)] += 1
        else:
            feedbacks[save_feedback(conn, line.payload)] += 1
    return IngestResult(
        invocations=SaveCounts(invocations[True], invocations[False]),
        feedbacks=SaveCounts(feedbacks[True], feedbacks[False]),
    )
