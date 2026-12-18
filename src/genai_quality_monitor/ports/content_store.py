from __future__ import annotations

from typing import Protocol

from ..core.models import ContentRecord


class ContentStore(Protocol):
    """仮名化済みの入出力テキストの読み出し口（読み取り専用）。

    本文の持ち主は既存基盤（Ingest が S3 に保存・90日TTL）で、本システムは書き込まない。
    """

    def get(self, trace_id: str) -> ContentRecord | None:
        """見つからない（TTL で消えた場合を含む）ときは None。"""
        ...

    def find_by_message(self, product_id: str, message_id: str) -> ContentRecord | None:
        """trace_id が無い人間評価を回答に結ぶために、product_id と message_id で引く（D-98）。

        見つからないときは None。複数あれば回答日時の最も早いもの（先着を正とする）。
        """
        ...
