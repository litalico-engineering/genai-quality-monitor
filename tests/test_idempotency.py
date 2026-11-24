from __future__ import annotations

import unittest

from genai_quality_monitor.core.idempotency import IdempotencyKeyError, compute_idempotency_key

TRACE = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"


def llm(ts: str = "2026-11-10T16:30:00Z", **identity) -> dict:
    return {"timestamp": ts, "identity": {"product_id": "product-a", "trace_id": TRACE, **identity},
            "usage": {"input_tokens": 1}}


class IdempotencyKeyTest(unittest.TestCase):
    def test_same_trace_and_timestamp_is_duplicate_even_if_content_differs(self) -> None:
        a = llm()
        b = dict(llm(), usage={"input_tokens": 999})  # ADR: trace_id + timestamp で判定
        self.assertEqual(compute_idempotency_key("llm_invocation", a),
                         compute_idempotency_key("llm_invocation", b))

    def test_timestamp_notation_is_normalized(self) -> None:
        self.assertEqual(
            compute_idempotency_key("llm_invocation", llm("2026-11-10T16:30:00Z")),
            compute_idempotency_key("llm_invocation", llm("2026-11-11T01:30:00+09:00")),
        )

    def test_different_timestamp_or_event_type_is_not_duplicate(self) -> None:
        base = compute_idempotency_key("llm_invocation", llm())
        self.assertNotEqual(base, compute_idempotency_key("llm_invocation", llm("2026-11-10T16:30:01Z")))
        self.assertNotEqual(base, compute_idempotency_key("feedback", llm()))

    def test_feedback_without_trace_id_uses_message_id(self) -> None:
        fb = {"timestamp": "2026-11-10T17:00:00Z",
              "identity": {"product_id": "product-a", "trace_id": None, "message_id": "msg-1"}}
        self.assertEqual(compute_idempotency_key("feedback", fb),
                         "feedback#product-a/msg-1#2026-11-10T17:00:00Z")

    def test_judge_result_uses_evaluated_at(self) -> None:
        jr = {"trace_id": TRACE, "evaluated_at": "2026-11-10T16:31:00Z"}
        self.assertEqual(compute_idempotency_key("judge_result", jr),
                         f"judge_result#{TRACE}#2026-11-10T16:31:00Z")

    def test_missing_or_invalid_fields_raise(self) -> None:
        cases = [
            ("llm_invocation", {"timestamp": "2026-11-10T16:30:00Z"}),
            ("llm_invocation", llm(trace_id=None)),
            ("llm_invocation", llm("not-a-date")),
            ("llm_invocation", llm("2026-11-10T16:30:00")),  # タイムゾーンなし
            ("feedback", {"timestamp": "2026-11-10T17:00:00Z", "identity": {"product_id": "product-a"}}),
            ("judge_result", {"trace_id": TRACE}),
        ]
        for etype, payload in cases:
            with self.subTest(etype=etype, payload=payload), self.assertRaises(IdempotencyKeyError):
                compute_idempotency_key(etype, payload)


if __name__ == "__main__":
    unittest.main()
