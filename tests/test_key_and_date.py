"""compute_idempotency_key（IK）・target_date_jst（TJ）・to_utc_iso / parse_utc（TU）の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の IK・TJ・TU。文言は 3-15 の形。
`{値}` は repr() で書く決まり（D-25 U4）なので、TJ・TU の期待値は datetime の repr() の形に頼る。
repr() の形は Python の版で変わりにくく、決まりどおりなので、この依存はわざと残している。
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone, tzinfo

from genai_quality_monitor.core.errors import CoreInputError, CoreInputErrorCode
from genai_quality_monitor.core.idempotency import IdempotencyKeyError, compute_idempotency_key
from genai_quality_monitor.core.timeutil import parse_utc, target_date_jst, to_utc_iso

TS = "2026-11-26T01:00:00Z"
TRACE = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"


class _NoOffset(tzinfo):
    """tzinfo はあるが utcoffset() が None（Python の定義では naive）。"""

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return None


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

    def test_ik14_fraction_digits_are_all_kept(self) -> None:
        # RFC 3339 の小数秒は桁数に上限が無い。マイクロ秒で切ると別のイベントが同じキーになる（D-86）
        a = compute_idempotency_key("judge_result", judge("2026-11-26T10:00:00.123456789+09:00"))
        b = compute_idempotency_key("judge_result", judge("2026-11-26T10:00:00.123456001+09:00"))
        self.assertEqual(a, "judge_result#t1#2026-11-26T01:00:00.123456789Z")
        self.assertNotEqual(a, b)

    def test_ik15_trailing_zeros_of_fraction_are_the_same_instant(self) -> None:
        keys = {compute_idempotency_key("judge_result", judge(ts)) for ts in
                ["2026-11-26T01:00:00.120Z", "2026-11-26T01:00:00.12Z", "2026-11-26T01:00:00.1200000000Z"]}
        self.assertEqual(keys, {"judge_result#t1#2026-11-26T01:00:00.12Z"})
        keys = {compute_idempotency_key("judge_result", judge(ts)) for ts in
                ["2026-11-26T01:00:00Z", "2026-11-26T01:00:00.000Z", "2026-11-26T10:00:00.0+09:00"]}
        self.assertEqual(keys, {"judge_result#t1#2026-11-26T01:00:00Z"})

    def test_ik16_not_rfc3339_is_invalid(self) -> None:
        # ISO 8601 でも RFC 3339 の date-time ではない形と、存在しない日時（閏秒の 60 秒を含む）（D-86）
        for ts in [
            "2026-11-26 01:00:00Z",       # 日付と時刻の間が空白
            "20261126T010000Z",           # 区切りの無い形
            "2026-11-26T01:00Z",          # 秒が無い
            "2026-11-26T01:00:00+0900",   # オフセットにコロンが無い
            "2026-11-26T01:00:00.Z",      # 小数点の後に数字が無い
            "2026-11-26",                 # 日付だけ
            "2026-02-30T01:00:00Z",       # 存在しない日付
            "2026-12-31T23:59:60Z",       # 閏秒（RFC 3339 では書けるが、datetime で表せない）
            "２０２６-11-26T01:00:00Z",   # 全角の数字
        ]:
            with self.subTest(ts=ts):
                self.assertKeyError("judge_result", judge(ts), f"evaluated_at が不正な日時です（値: {ts!r}）")

    def test_ik17_lowercase_t_and_z_are_accepted(self) -> None:
        # RFC 3339 5.6 の NOTE で小文字も許される
        key = compute_idempotency_key("judge_result", judge("2026-11-26t01:00:00z"))
        self.assertEqual(key, f"judge_result#t1#{TS}")

    def test_ik18_separators_in_ids_are_escaped(self) -> None:
        # 区切りの # や / は置き換えてキーに入れる。% を先に置き換える（D-94。D-87 を変更）
        self.assertEqual(compute_idempotency_key("judge_result", judge(TS, trace_id="t#1")), f"judge_result#t%231#{TS}")
        cases = [
            ({"product_id": "p/m", "message_id": "x"}, f"feedback#p%2Fm/x#{TS}"),
            ({"product_id": "p", "message_id": "m/x"}, f"feedback#p/m%2Fx#{TS}"),
            ({"product_id": "p", "message_id": "m%2Fx"}, f"feedback#p/m%252Fx#{TS}"),  # 元の % と区別できる
            ({"product_id": "p.a", "message_id": "メッセージ 1\n"}, f"feedback#p.a/メッセージ 1\n#{TS}"),  # ほかは置き換えない
        ]
        for identity, key in cases:
            with self.subTest(identity=identity):
                self.assertEqual(compute_idempotency_key("feedback", {"identity": identity, "timestamp": TS}), key)
        # 置き換えの前は同じキーになっていた組が、別のキーになる
        a = compute_idempotency_key("feedback", {"identity": {"product_id": "p/m", "message_id": "x"}, "timestamp": TS})
        b = compute_idempotency_key("feedback", {"identity": {"product_id": "p", "message_id": "m/x"}, "timestamp": TS})
        self.assertNotEqual(a, b)

    def test_ik18b_non_string_id_is_error(self) -> None:
        self.assertKeyError("feedback", {"identity": {"product_id": "p", "message_id": 1}, "timestamp": TS},
                            "identity.message_id が文字列ではありません（値: 1）")

    def test_ik19_ids_in_canonical_form_are_accepted(self) -> None:
        payload = {"identity": {"product_id": "product-a", "message_id": "msg-1"}, "timestamp": TS}
        self.assertEqual(compute_idempotency_key("feedback", payload), f"feedback#product-a/msg-1#{TS}")
        self.assertEqual(compute_idempotency_key("judge_result", judge(TS, trace_id=TRACE)), f"judge_result#{TRACE}#{TS}")
        payload = {"identity": {"product_id": "product_c", "message_id": "M_01"}, "timestamp": TS}
        self.assertEqual(compute_idempotency_key("feedback", payload), f"feedback#product_c/M_01#{TS}")


class TargetDateJstTest(unittest.TestCase):
    def test_tj01_utc_14_59_59_is_same_day_in_jst(self) -> None:
        self.assertEqual(target_date_jst(datetime(2026, 11, 25, 14, 59, 59, tzinfo=timezone.utc)), date(2026, 11, 25))

    def test_tj02_utc_15_00_00_is_next_day_in_jst(self) -> None:
        self.assertEqual(target_date_jst(datetime(2026, 11, 25, 15, 0, 0, tzinfo=timezone.utc)), date(2026, 11, 26))

    def test_tj03_naive_datetime_is_error(self) -> None:
        with self.assertRaises(ValueError) as cm:
            target_date_jst(datetime(2026, 11, 25))
        self.assertEqual(str(cm.exception), "日時にタイムゾーンがありません（値: datetime.datetime(2026, 11, 25, 0, 0)）")

    def test_tj04_not_a_datetime_is_not_a_date_error(self) -> None:
        for value, shown in [(date(2026, 11, 25), "datetime.date(2026, 11, 25)"), ("2026-11-25", "'2026-11-25'")]:
            with self.subTest(value=value), self.assertRaises(CoreInputError) as cm:
                target_date_jst(value)  # type: ignore[arg-type]
            self.assertEqual(cm.exception.code, CoreInputErrorCode.NOT_A_DATE)
            self.assertIsNone(cm.exception.expected)
            self.assertEqual(cm.exception.actual, value)
            self.assertEqual(str(cm.exception), f"日時（datetime）で渡してください（値: {shown}）")

    def test_tj05_tzinfo_without_offset_is_naive(self) -> None:
        # 実行環境のタイムゾーンで黙って読まない（D-88）
        dt = datetime(2026, 11, 25, 20, 0, tzinfo=_NoOffset())
        with self.assertRaises(ValueError) as cm:
            target_date_jst(dt)
        self.assertEqual(str(cm.exception), f"日時にタイムゾーンがありません（値: {dt!r}）")


class UtcConversionTest(unittest.TestCase):
    def test_tu01_to_utc_iso_rejects_naive_and_non_datetime(self) -> None:
        with self.assertRaises(ValueError) as cm:
            to_utc_iso(datetime(2026, 11, 25))
        self.assertEqual(str(cm.exception), "日時にタイムゾーンがありません（値: datetime.datetime(2026, 11, 25, 0, 0)）")
        with self.assertRaises(CoreInputError) as cm:
            to_utc_iso(date(2026, 11, 25))  # type: ignore[arg-type]
        self.assertEqual(cm.exception.code, CoreInputErrorCode.NOT_A_DATE)
        self.assertEqual(str(cm.exception), "日時（datetime）で渡してください（値: datetime.date(2026, 11, 25)）")

    def test_tu02_parse_utc_messages(self) -> None:
        cases = [
            ("2026-11-26T01:00:00", "日時にタイムゾーンがありません（値: '2026-11-26T01:00:00'）"),
            ("not-a-date", "日時として読めません（値: 'not-a-date'）"),
            ("9999-12-31T23:59:59-01:00", "日時として読めません（値: '9999-12-31T23:59:59-01:00'）"),
            (1764118800, "日時として読めません（値: 1764118800）"),
        ]
        for value, message in cases:
            with self.subTest(value=value), self.assertRaises(ValueError) as cm:
                parse_utc(value)  # type: ignore[arg-type]
            self.assertEqual(str(cm.exception), message)

    def test_tu03_parse_utc_keeps_microseconds_and_truncates_beyond(self) -> None:
        # datetime はマイクロ秒までしか持てない。7桁目からは切り捨て（キーは normalize_utc_iso で全桁: D-86）
        self.assertEqual(
            parse_utc("2026-11-26T10:00:00.1234567+09:00"),
            datetime(2026, 11, 26, 1, 0, 0, 123456, tzinfo=timezone.utc),
        )
        self.assertEqual(parse_utc("2026-11-26T01:00:00.5Z"), datetime(2026, 11, 26, 1, 0, 0, 500000, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
