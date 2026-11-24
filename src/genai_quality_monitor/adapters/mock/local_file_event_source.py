"""生イベントの読み込み口のモック。JSON Lines を読む。

本番では、クロスアカウントで届いたイベントを Ingest（既存基盤）が保存した
S3 / DynamoDB から読み出す実装に差し替える（本システムは既存リポジトリを書き換えない）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator, Sequence

from ...core.idempotency import IdempotencyKeyError, compute_idempotency_key
from ...core.models import RawEvent, RejectedEvent


class LocalFileEventSource:
    """ディレクトリ内の *.jsonl（または指定ファイル）を1行1イベントとして読む。

    - 空行は無視する
    - JSON として読めない行、オブジェクトでない行、event_type がない行、
      冪等性キー（trace_id + timestamp）を作れない行は rejected に入れる
    - スキーマ検証は取り込み側の責務で、ここでは行わない
    """

    def __init__(self, *paths: str | Path) -> None:
        if not paths:
            raise ValueError("読み込み元を1つ以上指定してください")
        self._paths = [Path(p) for p in paths]
        self._rejected: list[RejectedEvent] = []

    @property
    def rejected(self) -> Sequence[RejectedEvent]:
        return tuple(self._rejected)

    def _files(self) -> list[Path]:
        files: list[Path] = []
        for p in self._paths:
            if p.is_dir():
                files.extend(sorted(p.glob("*.jsonl")))
            elif p.is_file():
                files.append(p)
            else:
                raise FileNotFoundError(p)
        return files

    def read(self, event_type: str | None = None) -> Iterator[RawEvent]:
        self._rejected = []
        for file in self._files():
            with file.open(encoding="utf-8") as f:
                for lineno, line in enumerate(f, start=1):
                    text = line.strip()
                    if not text:
                        continue
                    source = f"{file.name}:{lineno}"
                    try:
                        payload = json.loads(text)
                    except json.JSONDecodeError as e:
                        self._rejected.append(RejectedEvent(source, f"JSON として読めません: {e.msg}", text))
                        continue
                    if not isinstance(payload, dict):
                        self._rejected.append(RejectedEvent(source, "JSON オブジェクトではありません", text))
                        continue
                    etype = payload.get("event_type")
                    if not isinstance(etype, str) or not etype:
                        self._rejected.append(RejectedEvent(source, "event_type がありません", text))
                        continue
                    if event_type is not None and etype != event_type:
                        continue
                    try:
                        key = compute_idempotency_key(etype, payload)
                    except IdempotencyKeyError as e:
                        self._rejected.append(RejectedEvent(source, str(e), text))
                        continue
                    yield RawEvent(event_type=etype, payload=payload, idempotency_key=key, source=source)
