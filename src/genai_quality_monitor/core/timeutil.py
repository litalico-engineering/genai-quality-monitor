"""日時の扱い。イベントは UTC、日次の基準日判定は JST で行う。"""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def parse_utc(timestamp: str) -> datetime:
    """ISO 8601 文字列を UTC の aware datetime にする。タイムゾーンなしは不正とする。"""
    dt = datetime.fromisoformat(timestamp)
    if dt.tzinfo is None:
        raise ValueError(f"timestamp にタイムゾーンがありません: {timestamp!r}")
    return dt.astimezone(timezone.utc)


def to_utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetime は扱いません")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def target_date_jst(dt: datetime) -> date:
    """基準日判定用の JST 日付。タイムゾーンの無い日時は ValueError（文言は 3-15: D-25 R1）。"""
    if dt.tzinfo is None:
        raise ValueError(f"日時にタイムゾーンがありません（値: {dt!r}）")
    return dt.astimezone(JST).date()
