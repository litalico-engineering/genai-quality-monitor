"""人間フィードバックを SQLite に保存する。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from ...core.feedback_id import feedback_id
from ...core.timeutil import jst_date, parse_utc
from .invocations import insert_if_absent


def save_feedback(conn: sqlite3.Connection, payload: Mapping[str, Any]) -> bool:
    """契約検証を通った1件を保存する。同じ feedback_id の行がすでにあれば False（R2）。"""
    identity, feedback = payload["identity"], payload["feedback"]
    timestamp = parse_utc(payload["timestamp"])
    with conn:
        return insert_if_absent(
            conn,
            "feedbacks",
            "feedback_id",
            {
                "feedback_id": feedback_id(payload),
                "product_id": identity["product_id"],
                "message_id": identity["message_id"],
                "trace_id": identity.get("trace_id"),
                "rating": feedback["rating"],
                "comment": feedback.get("comment"),
                "category": feedback.get("category"),
                "timestamp_utc": timestamp.isoformat(),
                "date_jst": jst_date(timestamp),
            },
        )
