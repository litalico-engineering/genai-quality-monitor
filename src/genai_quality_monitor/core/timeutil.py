"""日時の扱い。日時は UTC にそろえ、日ごとの集計に使う日付だけを JST で決める。"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def parse_utc(timestamp: str) -> datetime:
    """契約検証を通った日時（RFC 3339）を、UTC の日時にする。

    契約は T と Z の小文字も通すが、fromisoformat は小文字の z を読めないので、大文字にそろえる（P8）。
    """
    return datetime.fromisoformat(timestamp.upper()).astimezone(UTC)


def jst_date(timestamp: datetime) -> str:
    """集計で数える日（JST の YYYY-MM-DD）。タイムゾーンの付いた日時を渡す。"""
    return timestamp.astimezone(JST).date().isoformat()
