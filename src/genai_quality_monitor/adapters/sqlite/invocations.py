"""LLM呼び出し記録を SQLite に保存する。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from ...core.timeutil import jst_date, parse_utc


def connect(path: str | Path) -> sqlite3.Connection:
    """接続し、テーブルが無ければ作る。閉じるのは呼び出し側。"""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    # SQLite は、接続ごとに有効にしないと外部キー（content_ref）を確かめない
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(resources.files(__package__).joinpath("schema.sql").read_text(encoding="utf-8"))
    return conn


def _insert_if_absent(conn: sqlite3.Connection, table: str, row: Mapping[str, Any]) -> bool:
    """主キーの行が無ければ書いて True。あれば何も変えずに False。確定（commit）は呼び出し側。"""
    columns = ", ".join(row)
    values = ", ".join(f":{column}" for column in row)
    cur = conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({values}) ON CONFLICT (trace_id) DO NOTHING", row
    )
    return cur.rowcount == 1


def save_llm_invocation(conn: sqlite3.Connection, payload: Mapping[str, Any]) -> bool:
    """契約検証を通った1件を保存する。同じ trace_id の行がすでにあれば False（R1）。"""
    identity, model, usage = payload["identity"], payload["model"], payload["usage"]
    trace_id = identity["trace_id"]
    content = payload.get("content")
    timestamp = parse_utc(payload["timestamp"])
    # 2つのテーブルを一緒に確定する。片方だけ残ると、保存の失敗と、テキストの無い記録を見分けられない（P9）
    with conn:
        # contents が先。content_ref は、すでにある行しか指せない（P10）
        if content is not None:
            _insert_if_absent(
                conn,
                "contents",
                {
                    "trace_id": trace_id,
                    "input_text": content.get("input_text"),
                    "output_text": content.get("output_text"),
                },
            )
        return _insert_if_absent(
            conn,
            "llm_invocations",
            {
                "trace_id": trace_id,
                "product_id": identity["product_id"],
                "message_id": identity.get("message_id"),
                "model_id": model["model_id"],
                "prompt_version": model.get("prompt_version"),
                "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"],
                "content_ref": trace_id if content is not None else None,
                "timestamp_utc": timestamp.isoformat(),
                "date_jst": jst_date(timestamp),
            },
        )
