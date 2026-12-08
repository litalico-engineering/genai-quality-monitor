"""日時の扱い。イベントは UTC、日次の基準日判定は JST で行う。

文字列の日時は RFC 3339 の date-time（正本スキーマの `format: date-time`）として読む（D-86）。
文言は設計 3-15 の形（D-88）。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from .errors import CoreInputError, CoreInputErrorCode

JST = ZoneInfo("Asia/Tokyo")

# RFC 3339 5.6 の date-time。T と Z は小文字も許す（RFC 3339 5.6 の NOTE）。小数秒の桁数に上限は無い。
_RFC3339 = re.compile(
    r"(?P<base>\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2})"
    r"(?:\.(?P<frac>\d+))?"
    r"(?P<offset>[Zz]|[+-]\d{2}:\d{2})"
)


def _unreadable(value: object) -> ValueError:
    return ValueError(f"日時として読めません（値: {value!r}）")


def _no_timezone(value: object) -> ValueError:
    return ValueError(f"日時にタイムゾーンがありません（値: {value!r}）")


def _require_aware(dt: object) -> datetime:
    """aware な datetime であることを確かめる（D-88）。

    `datetime` でなければ（`date` や文字列も）`CoreInputError(NOT_A_DATE)`。
    タイムゾーンの判定は `utcoffset()` で行う。`tzinfo` があっても `utcoffset()` が `None` なら naive
    （Python の定義）で、`astimezone` が実行環境のタイムゾーンとみなしてしまうため。
    """
    if not isinstance(dt, datetime):
        raise CoreInputError(
            CoreInputErrorCode.NOT_A_DATE,
            expected=None,
            actual=dt,
            message=f"日時（datetime）で渡してください（値: {dt!r}）",
        )
    if dt.utcoffset() is None:
        raise _no_timezone(dt)
    return dt


def _parse(timestamp: object) -> tuple[datetime, str]:
    """RFC 3339 の文字列を、秒までの UTC の datetime と、小数秒の数字（末尾の 0 を除く）に分ける。"""
    if not isinstance(timestamp, str):
        raise _unreadable(timestamp)
    m = _RFC3339.fullmatch(timestamp)
    if m is None:
        # タイムゾーンだけが無い形は、読めない形と分けて伝える（D-25 R1）。
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?", timestamp):
            raise _no_timezone(timestamp)
        raise _unreadable(timestamp)
    offset = m["offset"].upper().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(m["base"].upper() + offset).astimezone(timezone.utc)
    except (ValueError, OverflowError) as e:
        # 存在しない日付・時刻（2/30、25時、閏秒の 60 秒）や、UTC にすると 1〜9999 年の外に出る日時。
        raise _unreadable(timestamp) from e
    return dt, (m["frac"] or "").rstrip("0")


def parse_utc(timestamp: str) -> datetime:
    """RFC 3339 の文字列を UTC の aware datetime にする。

    datetime はマイクロ秒までしか持てないので、7桁目からの小数秒は切り捨てる。
    重複を見分けるキーには `normalize_utc_iso` を使う（全桁を残す: D-86）。
    """
    dt, frac = _parse(timestamp)
    return dt.replace(microsecond=int(frac[:6].ljust(6, "0"))) if frac else dt


def normalize_utc_iso(timestamp: str) -> str:
    """RFC 3339 の文字列を UTC の `Z` 付きの形にそろえる。小数秒は全桁を残し、末尾の 0 は落とす（D-86）。

    `+09:00` と `Z`、`.120` と `.12` と `.1200` のような表記ゆれを同じ文字列にする。
    """
    dt, frac = _parse(timestamp)
    return dt.replace(tzinfo=None).isoformat(timespec="seconds") + (f".{frac}" if frac else "") + "Z"


def to_utc_iso(dt: datetime) -> str:
    _require_aware(dt)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def target_date_jst(dt: datetime) -> date:
    """基準日判定用の JST 日付。文言は 3-15（D-25 R1・D-88）。"""
    return _require_aware(dt).astimezone(JST).date()

