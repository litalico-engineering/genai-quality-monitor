"""契約検証のテスト。

届いたイベントを保存する前に、基盤の契約（schemas/）どおりかを確かめる。
V1〜V8 は docs/notes/dev-policy-2026-12-late/test-cases.md の2節の ID。詳しい理由もそこにある。
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.contract_validator import ContractValidator

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
VALID_DIR = SCHEMA_DIR / "examples" / "valid"
INVALID_DIR = SCHEMA_DIR / "examples" / "invalid"

TRACE_ID_1 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"

TIMESTAMP_WITHOUT_TIMEZONE = "2026-12-23T20:00:00"


def _llm_invocation(trace_id: str = TRACE_ID_1, **overrides: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_type": "llm_invocation",
        "timestamp": "2026-12-23T11:00:00Z",
        "identity": {"product_id": "product-a", "trace_id": trace_id},
        "model": {"model_id": "answer-model-v1"},
        "usage": {"input_tokens": 1, "output_tokens": 1},
        **overrides,
    }


def _feedback(**overrides: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_type": "feedback",
        "timestamp": "2026-12-23T11:01:00Z",
        "identity": {"product_id": "product-a", "message_id": "msg-001"},
        "feedback": {"rating": "thumbs_down"},
        **overrides,
    }


def _events_outside_the_four_types() -> dict[str, dict[str, Any]]:
    """event_type が契約の4種類以外のイベント。「それ以外」は無限にあるので、種類ごとに代表を1つ選ぶ。"""
    without_event_type = _llm_invocation()
    del without_event_type["event_type"]
    return {
        "知らない文字列": _llm_invocation(event_type="unknown"),
        "空文字": _llm_invocation(event_type=""),
        "null": _llm_invocation(event_type=None),
        "項目なし": without_event_type,
        "数字": _llm_invocation(event_type=1),
        "配列": _llm_invocation(event_type=[]),
    }


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class ContractValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = ContractValidator(SCHEMA_DIR)

    # V1・V2 の例は、基盤の契約リポジトリ（正本）の写し。正本の CI と同じ判定になることを確かめる。
    # 件数は schemas/README.md の表と同じ。正本を取り直して件数が変わったら、ここも合わせる
    def test_v1_valid_examples_have_no_violations(self) -> None:
        paths = sorted(VALID_DIR.glob("*.json"))
        # 読み間違いで0件になると、下のくり返しは何も確かめずに成功するため、件数も見る
        self.assertEqual(len(paths), 15)
        for path in paths:
            with self.subTest(example=path.name):
                self.assertEqual(self.validator.validate(_load(path)), [])

    def test_v2_invalid_examples_have_violations(self) -> None:
        paths = sorted(INVALID_DIR.glob("*.json"))
        self.assertEqual(len(paths), 32)
        for path in paths:
            with self.subTest(example=path.name):
                self.assertNotEqual(self.validator.validate(_load(path)), [])

    def test_v3_timestamp_without_timezone_is_a_violation(self) -> None:
        # タイムゾーンが無いと JST の日付が決まらず、日ごとの集計がずれる。
        # 保存した後では正しい時刻に直せないので、入口で弾く。
        # 日時の形は FormatChecker を渡さないと検査されない。渡し忘れても V1・V2 は通る
        for event in (
            _llm_invocation(timestamp=TIMESTAMP_WITHOUT_TIMEZONE),
            _feedback(timestamp=TIMESTAMP_WITHOUT_TIMEZONE),
        ):
            with self.subTest(event_type=event["event_type"]):
                violations = self.validator.validate(event)
                self.assertEqual([v.path for v in violations], ["timestamp"])

    # V4：契約の4種類だけを通し、それ以外はすべて違反にする
    def test_v4_event_type_outside_the_four_types_is_a_violation(self) -> None:
        for name, event in _events_outside_the_four_types().items():
            with self.subTest(event_type=name):
                self.assertNotEqual(self.validator.validate(event), [])


if __name__ == "__main__":
    unittest.main()
