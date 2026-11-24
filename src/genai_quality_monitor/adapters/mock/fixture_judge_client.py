"""Judge LLM 呼び出しの代わりに、事前に用意した生評価を返すモック。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from ...core.judge_result import parse_judge_result
from ...core.models import JudgeRequest, RawJudgeResult
from ...ports.judge_client import JudgeUnavailableError


class FixtureJudgeClient:
    """trace_id をキーに生評価を引く。見つからなければ JudgeUnavailableError。"""

    def __init__(self, results: Mapping[str, RawJudgeResult]) -> None:
        self._results = dict(results)
        self.requests: list[JudgeRequest] = []  # 呼び出し履歴（テスト・確認用）

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "FixtureJudgeClient":
        results: dict[str, RawJudgeResult] = {}
        with Path(path).open(encoding="utf-8") as f:
            for lineno, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    result = parse_judge_result(json.loads(line))
                except ValueError as e:  # JSONDecodeError も ValueError
                    raise ValueError(f"{Path(path).name}:{lineno}: {e}") from e
                if result.trace_id in results:
                    raise ValueError(f"{Path(path).name}:{lineno}: trace_id が重複しています")
                results[result.trace_id] = result
        return cls(results)

    def evaluate(self, request: JudgeRequest) -> RawJudgeResult:
        self.requests.append(request)
        try:
            result = self._results[request.trace_id]
        except KeyError:
            raise JudgeUnavailableError(
                f"trace_id={request.trace_id} の生評価が fixture にありません"
            ) from None
        if result.product_id != request.product_id:
            raise JudgeUnavailableError(
                f"trace_id={request.trace_id} の product_id が一致しません"
            )
        return result
