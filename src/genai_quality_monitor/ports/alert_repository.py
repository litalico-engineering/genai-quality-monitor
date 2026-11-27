from __future__ import annotations

from datetime import date
from typing import Protocol, Sequence

from ..core.models import Alert


class AlertRepository(Protocol):
    """発火したアラートの履歴（1年保持）。レポートで「アラート多発」を見せるために使う。"""

    def replace_for_day(self, target_date: date, product_id: str, alerts: Sequence[Alert]) -> None:
        """基準日・プロダクトのアラートを丸ごと置き換える（同じ日を再実行しても重複しない）。

        alerts が空なら、その日のアラートは無しになる。
        各 Alert の target_date / product_id が引数と違えば ValueError。
        """
        ...

    def list_by_date_range(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[Alert]:
        """target_date が期間内のアラートを、日付・プロダクト・種別の順で返す。"""
        ...

    def purge_before(self, cutoff: date) -> int:
        """target_date が cutoff より前のアラートを削除し、削除件数を返す。"""
        ...
