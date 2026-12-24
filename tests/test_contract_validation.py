"""契約検証のテスト。

届いたイベントを保存する前に、基盤の契約（schemas/）どおりかを確かめる。
ファイルの検証では、各行を次の3つのどれか1つに分ける。違反の行があっても、後ろの行を漏らさない。

- accepted：契約どおりで、保存の対象
- rejected：上の accepted と下の out_of_scope 以外のすべて。契約違反と、イベントとして読めない行
- out_of_scope：契約どおりだが、12月は保存しない種類（agent_step・review_result）。「対象外」と呼ぶ

V1〜V10 は docs/notes/dev-policy-2026-12-late/test-cases.md の2節の ID。詳しい理由もそこにある。
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from genai_quality_monitor.adapters.contract_validator import (
    ContractValidator,
    FileValidation,
    validate_file,
)

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
VALID_DIR = SCHEMA_DIR / "examples" / "valid"
INVALID_DIR = SCHEMA_DIR / "examples" / "invalid"

TRACE_ID_1 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"
TRACE_ID_2 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6C"
TRACE_ID_3 = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6D"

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

    def _validate_lines(self, *lines: str | bytes) -> FileValidation:
        """lines を1つの JSONL に書いて検証する。末尾の改行の後ろを違反に数える誤りも見つけるため、改行で終える。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "events.jsonl"
            raw = [line.encode("utf-8") if isinstance(line, str) else line for line in lines]
            path.write_bytes(b"".join(line + b"\n" for line in raw))
            return validate_file(path, self.validator)

    def _assert_only_line_2_is_rejected(self, result: FileValidation) -> None:
        self.assertEqual(
            [(line.lineno, line.payload["identity"]["trace_id"]) for line in result.accepted],
            [(1, TRACE_ID_1), (3, TRACE_ID_3)],
        )
        self.assertEqual([line.lineno for line in result.rejected], [2])
        self.assertNotEqual(result.rejected[0].violations, [])
        self.assertEqual(result.out_of_scope, [])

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

    def test_violation_message_does_not_contain_input_values(self) -> None:
        # 違反の理由は画面やログに出る。会話の本文が入ると、保存しないはずの場所に残る
        secret = "DUMMY-BODY"
        events = {
            "知らない event_type": _llm_invocation(
                event_type="unknown", content={"input_text": secret, "output_text": secret}
            ),
            "本文の型違い": _llm_invocation(content={"input_text": [secret], "output_text": None}),
            "content の型違い": _llm_invocation(content=[secret]),
        }
        for name, event in events.items():
            with self.subTest(event=name):
                violations = self.validator.validate(event)
                self.assertNotEqual(violations, [])
                for violation in violations:
                    self.assertNotIn(secret, violation.message)

    def test_violation_message_tells_which_rule_was_broken(self) -> None:
        without_model = _llm_invocation()
        del without_model["model"]
        self.assertIn("model", self.validator.validate(without_model)[0].message)
        wrong_type = _llm_invocation(usage={"input_tokens": "1", "output_tokens": 1})
        self.assertEqual(
            [(v.path, v.message) for v in self.validator.validate(wrong_type)],
            [("usage.input_tokens", 'type: "integer"')],
        )

    # V4：契約の4種類だけを通し、それ以外はすべて違反にする
    def test_v4_event_type_outside_the_four_types_is_a_violation(self) -> None:
        for name, event in _events_outside_the_four_types().items():
            with self.subTest(event_type=name):
                self.assertNotEqual(self.validator.validate(event), [])

    def test_v4_event_type_outside_the_four_types_is_not_out_of_scope(self) -> None:
        # 対象外は、保存しないと決めた agent_step・review_result だけ
        for name, event in _events_outside_the_four_types().items():
            with self.subTest(event_type=name):
                result = self._validate_lines(json.dumps(event))
                self.assertEqual([line.lineno for line in result.rejected], [1])
                self.assertEqual(result.out_of_scope, [])
                self.assertEqual(result.accepted, [])

    def test_v5_contract_violation_does_not_drop_later_lines(self) -> None:
        # 違反の場所を2つにする。件数を行ではなく場所で数える誤りがあると、2行目が2件になって見つかる
        two_violations = _llm_invocation(
            TRACE_ID_2, schema_version="2.0", usage={"input_tokens": -1, "output_tokens": 1}
        )
        result = self._validate_lines(
            json.dumps(_llm_invocation(TRACE_ID_1)),
            json.dumps(two_violations),
            json.dumps(_llm_invocation(TRACE_ID_3)),
        )
        self._assert_only_line_2_is_rejected(result)
        self.assertCountEqual(
            [v.path for v in result.rejected[0].violations],
            ["schema_version", "usage.input_tokens"],
        )

    def test_v6_unreadable_line_does_not_drop_later_lines(self) -> None:
        # 読めない行で例外を出すと、全体が止まって後ろの行を漏らす。例外にせず、違反として記録する
        unreadable_lines = {
            "閉じ括弧の無い JSON": json.dumps(_llm_invocation(TRACE_ID_2))[:-1],
            "UTF-8 として読めない": b"\xff",
            "オブジェクトでない JSON": "[1, 2]",
            "空行": "",
            "JSON の空白でない文字（U+00A0）が先頭にある": "\u00a0"
            + json.dumps(_llm_invocation(TRACE_ID_2)),
            "桁の多すぎる整数": json.dumps(_llm_invocation(TRACE_ID_2)).replace(
                '"input_tokens": 1', '"input_tokens": ' + "1" * 5_000
            ),
            "深すぎる入れ子（JSON として読む段階）": "[" * 200_000 + "]" * 200_000,
            # この深さは JSON としては読めるが、契約にかけると RecursionError になる
            "深すぎる入れ子（契約にかける段階）": '{"event_type": "unknown", "x": '
            + "[" * 100_000
            + "]" * 100_000
            + "}",
            "NaN": json.dumps(
                _llm_invocation(TRACE_ID_2, model={"model_id": "m", "temperature": float("nan")})
            ),
            # 文法は正しいが、読むと無限大になる
            "大きすぎる小数": json.dumps(
                _llm_invocation(TRACE_ID_2, model={"model_id": "m", "temperature": 0.5})
            ).replace("0.5", "1e999"),
            # 絵文字は2つで1組。途中で切れて片方だけになると、UTF-8 で書けない
            "片方だけのサロゲート": json.dumps(_llm_invocation(TRACE_ID_2, model={"model_id": "\ud83d"})),
        }
        for name, line in unreadable_lines.items():
            with self.subTest(line=name):
                result = self._validate_lines(
                    json.dumps(_llm_invocation(TRACE_ID_1)),
                    line,
                    json.dumps(_llm_invocation(TRACE_ID_3)),
                )
                self._assert_only_line_2_is_rejected(result)

    def test_v6_json_whitespace_around_a_line_is_accepted(self) -> None:
        # CRLF で書かれたファイルでは、行の終わりに CR が残る。JSON の空白なので、違反にしない
        result = self._validate_lines("\t " + json.dumps(_llm_invocation()) + " \r")
        self.assertEqual([line.lineno for line in result.accepted], [1])
        self.assertEqual(result.rejected, [])

    def test_v6_escaped_emoji_is_accepted(self) -> None:
        # json.dumps は絵文字を \\ud83d\\ude00 と書く。組がそろっていれば、違反にしない
        result = self._validate_lines(json.dumps(_llm_invocation(model={"model_id": "😀"})))
        self.assertEqual([line.payload["model"]["model_id"] for line in result.accepted], ["😀"])

    def test_v7_agent_step_and_review_result_are_out_of_scope(self) -> None:
        # 契約どおりなので違反にはしない。保存しないが、黙って捨てず、対象外として数える（R6）。
        # V7 の「保存は0行」は、LLM呼び出し記録を保存する PR で確かめる（保存の実装がまだ無い）
        events = [_load(VALID_DIR / "agent-step.json"), _load(VALID_DIR / "review-result.json")]
        for event in events:
            with self.subTest(event_type=event["event_type"]):
                self.assertEqual(self.validator.validate(event), [])

        result = self._validate_lines(*(json.dumps(event) for event in events))
        self.assertEqual(
            [(line.lineno, line.payload["event_type"]) for line in result.out_of_scope],
            [(1, "agent_step"), (2, "review_result")],
        )
        self.assertEqual(result.rejected, [])
        self.assertEqual(result.accepted, [])

    def test_v8_feedback_is_accepted(self) -> None:
        # 保存を 1月に回しても（C6）、人間フィードバックは「対象外」にしない。V1〜V7 では、この誤りに気づけない
        result = self._validate_lines(json.dumps(_feedback()))
        self.assertEqual(
            [(line.lineno, line.payload["event_type"]) for line in result.accepted],
            [(1, "feedback")],
        )
        self.assertEqual(result.rejected, [])
        self.assertEqual(result.out_of_scope, [])

    def test_v9_contract_violating_agent_step_and_review_result_are_rejected(self) -> None:
        # 検証より先に種類で分けると、契約違反が「対象外」に紛れて気づけない。V7 は正しい例なので見つけられない
        names = ("agent-step-unknown-status.json", "review-result-unknown-outcome.json")
        result = self._validate_lines(*(json.dumps(_load(INVALID_DIR / name)) for name in names))
        self.assertEqual([line.lineno for line in result.rejected], [1, 2])
        self.assertEqual(result.out_of_scope, [])
        self.assertEqual(result.accepted, [])

    def test_v10_missing_schema_is_reported_at_startup(self) -> None:
        # 起動時に見ないと、その種類の行が来たところで例外になり、ファイル全体の結果を返せない
        paths = sorted(SCHEMA_DIR.glob("*.schema.json"))
        self.assertEqual(len(paths), 6)
        for missing in paths:
            with self.subTest(missing=missing.name), tempfile.TemporaryDirectory() as d:
                for path in paths:
                    if path != missing:
                        shutil.copy(path, d)
                with self.assertRaises(FileNotFoundError) as caught:
                    ContractValidator(d)
                self.assertIn(_load(missing)["$id"], str(caught.exception))


if __name__ == "__main__":
    unittest.main()
