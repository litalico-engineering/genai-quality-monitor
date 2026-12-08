"""compute_idempotency_key（IK）と target_date_jst（TJ）の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の IK・TJ。文言は 3-15 の形。
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from genai_quality_monitor.core.idempotency import IdempotencyKeyError, compute_idempotency_key
from genai_quality_monitor.core.timeutil import target_date_jst

TS = "2026-11-26T01:00:00Z"


def judge(evaluated_at: object, trace_id: object = "t1") -> dict:
    return {"trace_id": trace_id, "evaluated_at": evaluated_at}


class IdempotencyKeyTest(unittest.TestCase):
    def assertKeyError(self, event_type: str, payload: dict, message: str) -> None:
        with self.assertRaises(IdempotencyKeyError) as cm:
            compute_idempotency_key(event_type, payload)
        self.assertEqual(str(cm.exception), message)

    def test_ik01_judge_result_key_is_trace_id_and_utc_evaluated_at(self) -> None:
        key = compute_idempotency_key("judge_result", judge("2026-11-26T10:00:00+09:00"))
        self.assertEqual(key, "judge_result#t1#2026-11-26T01:00:00Z")

    def test_ik02_llm_invocation_key_is_identity_trace_id_and_timestamp(self) -> None:
        key = compute_idempotency_key("llm_invocation", {"identity": {"trace_id": "t1"}, "timestamp": TS})
        self.assertEqual(key, f"llm_invocation#t1#{TS}")

    def test_ik03_feedback_without_trace_id_uses_product_and_message(self) -> None:
        key = compute_idempotency_key("feedback", {"identity": {"product_id": "p", "message_id": "m"}, "timestamp": TS})
        self.assertEqual(key, f"feedback#p/m#{TS}")

    def test_ik04_missing_trace_id_is_error(self) -> None:
        self.assertKeyError("judge_result", {"evaluated_at": TS}, "trace_id がありません")

    def test_ik05_naive_timestamp_is_error(self) -> None:
        self.assertKeyError(
            "judge_result", judge("2026-11-26T01:00:00"), "evaluated_at が不正な日時です（値: '2026-11-26T01:00:00'）"
        )

    def test_ik06_feedback_with_null_trace_id_uses_product_and_message(self) -> None:
        payload = {"identity": {"trace_id": None, "product_id": "p", "message_id": "m"}, "timestamp": TS}
        self.assertEqual(compute_idempotency_key("feedback", payload), f"feedback#p/m#{TS}")

    def test_ik07_feedback_with_trace_id_uses_trace_id(self) -> None:
        payload = {"identity": {"trace_id": "t1", "product_id": "p", "message_id": "m"}, "timestamp": TS}
        self.assertEqual(compute_idempotency_key("feedback", payload), f"feedback#t1#{TS}")

    def test_ik08_feedback_without_message_id_is_error(self) -> None:
        payload = {"identity": {"trace_id": None, "product_id": "p"}, "timestamp": TS}
        self.assertKeyError("feedback", payload, "identity.message_id がありません")

    def test_ik09_out_of_range_timestamp_is_invalid(self) -> None:
        # UTC にすると 9999 年を超える。OverflowError を漏らさない（D-85）
        self.assertKeyError(
            "judge_result",
            judge("9999-12-31T23:59:59-01:00"),
            "evaluated_at が不正な日時です（値: '9999-12-31T23:59:59-01:00'）",
        )

    def test_ik10_non_string_timestamp_is_invalid_not_missing(self) -> None:
        # 値はあるので「ありません」ではなく「不正な日時」（D-85）
        for value, shown in [(1764118800, "1764118800"), (True, "True"), (["x"], "['x']")]:
            with self.subTest(value=value):
                self.assertKeyError("judge_result", judge(value), f"evaluated_at が不正な日時です（値: {shown}）")

    def test_ik11_unreadable_timestamp_is_invalid(self) -> None:
        payload = {"identity": {"trace_id": "t1"}, "timestamp": "not-a-date"}
        self.assertKeyError("llm_invocation", payload, "timestamp が不正な日時です（値: 'not-a-date'）")

    def test_ik12_missing_identity_is_error(self) -> None:
        self.assertKeyError("llm_invocation", {"timestamp": TS}, "identity がありません")

    def test_ik13_feedback_without_product_id_is_error(self) -> None:
        payload = {"identity": {"message_id": "m"}, "timestamp": TS}
        self.assertKeyError("feedback", payload, "identity.product_id がありません")



class TargetDateJstTest(unittest.TestCase):
    def test_tj01_utc_14_59_59_is_same_day_in_jst(self) -> None:
        self.assertEqual(target_date_jst(datetime(2026, 11, 25, 14, 59, 59, tzinfo=timezone.utc)), date(2026, 11, 25))

    def test_tj02_utc_15_00_00_is_next_day_in_jst(self) -> None:
        self.assertEqual(target_date_jst(datetime(2026, 11, 25, 15, 0, 0, tzinfo=timezone.utc)), date(2026, 11, 26))

    def test_tj03_naive_datetime_is_error(self) -> None:
        with self.assertRaises(ValueError) as cm:
            target_date_jst(datetime(2026, 11, 25))
        self.assertEqual(str(cm.exception), "日時にタイムゾーンがありません（値: datetime.datetime(2026, 11, 25, 0, 0)）")



if __name__ == "__main__":
    unittest.main()
