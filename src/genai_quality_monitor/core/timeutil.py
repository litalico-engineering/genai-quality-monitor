"""日時の扱い。保存は UTC、日ごとに数えるときは JST の日付で行う。"""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def parse_utc(timestamp: str) -> datetime:
    """契約検証を通った日時（RFC 3339）を、UTC の日時にする。

    契約は T と Z の小文字も通すが、fromisoformat は小文字の z を読めないので、大文字にそろえる（P8）。
    """
    return datetime.fromisoformat(timestamp.upper()).astimezone(timezone.utc)


def to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def date_jst(dt: datetime) -> date:
    return dt.astimezone(JST).date()
