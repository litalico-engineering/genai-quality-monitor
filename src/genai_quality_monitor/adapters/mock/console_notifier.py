"""Slack 通知の代わりにコンソールへ出力するモック。"""

from __future__ import annotations

import json
import sys
from typing import Sequence, TextIO

from ...core.models import Alert, AlertKind

ALERT_LABELS = {
    AlertKind.BELOW_FLOOR: "① 最低許容ライン割れ",
    AlertKind.GRADUAL_DECLINE: "② 漸減",
    AlertKind.SUDDEN_DROP: "③ 急落",
    AlertKind.HARD_GATE_SPIKE: "④ 突発事故",
}


class ConsoleNotifier:
    def __init__(self, stream: TextIO | None = None, as_json: bool = False) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._as_json = as_json

    def notify(self, alerts: Sequence[Alert]) -> None:
        for alert in alerts:
            self._stream.write(self._format(alert) + "\n")
        self._stream.flush()

    def _format(self, alert: Alert) -> str:
        if self._as_json:
            return json.dumps(
                {
                    "kind": alert.kind.value,
                    "target_date": alert.target_date.isoformat(),
                    "product_id": alert.product_id,
                    "value": alert.value,
                    "threshold": alert.threshold,
                    "message": alert.message,
                },
                ensure_ascii=False,
            )
        product = f" [{alert.product_id}]" if alert.product_id else ""
        text = (
            f"[ALERT]{product} {alert.target_date.isoformat()} "
            f"{ALERT_LABELS[alert.kind]}: 値={alert.value:.3f} 閾値={alert.threshold:.3f}"
        )
        return f"{text} {alert.message}".rstrip()
