"""日時の扱い。日ごとの集計に合わせて、日時も日付も JST にそろえる。"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def parse_jst(timestamp: str) -> datetime:
    """契約検証を通った日時（RFC 3339）を、JST の日時にする。

    契約は T と Z の小文字も通すが、fromisoformat は小文字の z を読めないので、大文字にそろえる（P8）。
    """
    return datetime.fromisoformat(timestamp.upper()).astimezone(JST)
