"""build_thumbs_down_rows の単体テスト。

ケースは docs/test/unit_test_benchmark_report.md の 5-5（TD）。期間は 11/13〜11/26。
評価 E(...) は止める前の値（adjusted_score_unclamped）を持つ。フラットの止める前の値は一覧に
出ないので、調整後と同じ値にしておく。

人間評価は、アダプタが評価と同じ product_id・message_id で結び付けて渡す前提（D-89）。E(...) は
渡された人間評価の product_id・message_id を評価のものにそろえる。同じ評価に付いた人間評価は
「同じ回答」への付け直しなので、D-64 で1件だけが選ばれる。
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Mapping, Sequence

from genai_quality_monitor.core.calibration import build_thumbs_down_rows
from genai_quality_monitor.core.errors import CoreInputError, CoreInputErrorCode
from genai_quality_monitor.core.models import EvaluationRecord, EvaluationWithFeedback, FeedbackRecord, ThumbsDownRow
from genai_quality_monitor.core.timeutil import target_date_jst

from .core_fixtures import d

START, END = d(11, 13), d(11, 26)
JST_25_0900 = datetime(2026, 11, 25, 0, 0, tzinfo=timezone.utc)
JST_26_0900 = datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc)
JST_26_1000 = datetime(2026, 11, 26, 1, 0, tzinfo=timezone.utc)
DEFAULT_FB_TIME = datetime(2026, 11, 26, 1, 0, tzinfo=timezone.utc)  # JST 11/26 10:00


def down(
    key: str = "k1",
    comment: str | None = None,
    at: datetime = DEFAULT_FB_TIME,
    *,
    rating: str = "thumbs_down",
) -> FeedbackRecord:
    # product_id・message_id は E(...) が評価のものにそろえる
    return FeedbackRecord(
        idempotency_key=key,
        product_id="",
        message_id="",
        rating=rating,
        timestamp_utc=at,
        target_date_jst=target_date_jst(at),
        comment=comment,
    )


def up(key: str = "u1", at: datetime = DEFAULT_FB_TIME) -> FeedbackRecord:
    return down(key, at=at, rating="thumbs_up")


def E(
    trace_id: str,
    day: date = END,
    adjusted: float = 3.5,
    unclamped: float | None = 3.5,
    feedbacks: Sequence[FeedbackRecord] = (),
    *,
    product_id: str = "product_a",
    message_id: str | None = None,
    qc_scores: Mapping[str, float] | None = None,
    qc_reasons: Mapping[str, str | None] | None = None,
) -> EvaluationWithFeedback:
    record = EvaluationRecord(
        trace_id=trace_id,
        message_id=message_id or f"m-{trace_id}",
        product_id=product_id,
        idempotency_key=f"judge#{trace_id}",
        # JST の朝（UTC では前の日）にして、UTC の日付と取り違えたら分かるようにする
        evaluated_at_utc=datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(hours=4),
        target_date_jst=day,
        adjusted_score=adjusted,
        adjusted_score_unclamped=unclamped,
        flat_score=adjusted,
        flat_score_unclamped=unclamped,
        hard_gate_triggered=unclamped is None,
        qc_raw_labels={},
        qc_scores=dict(qc_scores or {}),
        qc_reasons=dict(qc_reasons or {}),
        qc_eligible={qc: True for qc in (qc_scores or {})},
        config_version="v1",
    )
    linked = tuple(replace(f, product_id=record.product_id, message_id=record.message_id) for f in feedbacks)
    return EvaluationWithFeedback(evaluation=record, feedbacks=linked)


def rows(*records: EvaluationWithFeedback):
    return build_thumbs_down_rows(records, START, END)


class ThumbsDownSelectionTest(unittest.TestCase):
    def test_td01_evaluation_with_thumbs_down_is_listed(self) -> None:
        result = rows(E("t1", feedbacks=[down(comment="答えがずれている")]))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].trace_id, "t1")
        self.assertEqual(result[0].comments, ("答えがずれている",))

    def test_td02_thumbs_up_only_is_not_listed(self) -> None:
        self.assertEqual(rows(E("t1", feedbacks=[up()])), ())

    def test_td03_evaluation_without_feedback_is_not_listed(self) -> None:
        self.assertEqual(rows(E("t1")), ())

    def test_td04_up_then_down_on_same_day_is_listed(self) -> None:
        result = rows(E("t1", feedbacks=[up("u1", JST_26_0900), down("k1", "不正確", JST_26_1000)]))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].comments, ("不正確",))

    def test_td05_both_ends_of_period_are_listed(self) -> None:
        result = rows(E("t1", d(11, 13), feedbacks=[down("k1")]), E("t2", d(11, 26), feedbacks=[down("k2")]))
        self.assertEqual(len(result), 2)

    def test_td06_days_outside_period_are_not_listed(self) -> None:
        result = rows(E("t1", d(11, 12), feedbacks=[down("k1")]), E("t2", d(11, 27), feedbacks=[down("k2")]))
        self.assertEqual(result, ())

    def test_td16_mixed_products_are_rejected(self) -> None:
        with self.assertRaises(CoreInputError) as cm:
            rows(
                E("t1", feedbacks=[down("k1")], product_id="product_b"),
                E("t2", feedbacks=[down("k2")], product_id="product_a"),
            )
        error = cm.exception
        self.assertEqual(error.code, CoreInputErrorCode.MIXED_PRODUCTS)
        self.assertIsNone(error.expected)
        self.assertEqual(error.actual, ("product_a", "product_b"))
        self.assertEqual(
            str(error), "1プロダクト分のデータに複数の product_id が含まれています（product_a, product_b）"
        )


class ThumbsDownCommentsTest(unittest.TestCase):
    def test_td07_down_changed_on_same_day_shows_only_latest(self) -> None:
        result = rows(E("t1", feedbacks=[down("k1", "A", JST_26_0900), down("k2", "B", JST_26_1000)]))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].comments, ("B",))

    def test_td08_same_feedback_twice_gives_one_comment(self) -> None:
        result = rows(E("t1", feedbacks=[down("k1", "A"), down("k1", "A")]))
        self.assertEqual(result[0].comments, ("A",))

    def test_td09_thumbs_down_without_comment_is_listed_with_no_comments(self) -> None:
        result = rows(E("t1", feedbacks=[down("k1", None)]))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].comments, ())

    def test_td25_empty_comment_is_treated_as_no_comment(self) -> None:
        result = rows(E("t1", feedbacks=[down("k1", "")]))
        self.assertEqual([(r.trace_id, r.comments) for r in result], [("t1", ())])

    def test_td26_whitespace_only_comment_is_treated_as_no_comment(self) -> None:
        for comment in (" ", "\n", "\u3000", " \t\n"):
            with self.subTest(comment=comment):
                result = rows(E("t1", feedbacks=[down("k1", comment)]))
                self.assertEqual([(r.trace_id, r.comments) for r in result], [("t1", ())])

    def test_td27_comment_with_surrounding_spaces_is_kept_as_is(self) -> None:
        result = rows(E("t1", feedbacks=[down("k1", "  不正確\n")]))
        self.assertEqual(result[0].comments, ("  不正確\n",))

    def test_td15_down_then_up_on_later_day_keeps_first_day_down(self) -> None:
        result = rows(E("t1", d(11, 25), feedbacks=[down("k1", "A", JST_25_0900), up("u1", JST_26_1000)]))
        self.assertEqual([(r.trace_id, r.comments) for r in result], [("t1", ("A",))])

    def test_td17_same_time_takes_larger_key_regardless_of_order(self) -> None:
        a, b = down("k1", "A", JST_26_1000), down("k2", "B", JST_26_1000)
        for feedbacks in ([a, b], [b, a]):
            with self.subTest(order=[f.idempotency_key for f in feedbacks]):
                self.assertEqual(rows(E("t1", feedbacks=feedbacks))[0].comments, ("B",))

    def test_td23_up_then_down_on_later_day_is_not_listed(self) -> None:
        self.assertEqual(rows(E("t1", d(11, 25), feedbacks=[up("u1", JST_25_0900), down("k1", "B", JST_26_1000)])), ())


class ThumbsDownOrderTest(unittest.TestCase):
    def test_td10_higher_adjusted_score_first(self) -> None:
        result = rows(E("t1", adjusted=2.0, unclamped=2.0, feedbacks=[down("k1")]),
                      E("t2", adjusted=3.8, unclamped=3.8, feedbacks=[down("k2")]))
        self.assertEqual([r.trace_id for r in result], ["t2", "t1"])

    def test_td11_same_adjusted_orders_by_higher_unclamped(self) -> None:
        result = rows(E("t1", adjusted=0.0, unclamped=-5.0, feedbacks=[down("k1")]),
                      E("t2", adjusted=0.0, unclamped=-0.5, feedbacks=[down("k2")]))
        self.assertEqual([r.trace_id for r in result], ["t2", "t1"])

    def test_td12_none_unclamped_comes_last(self) -> None:
        result = rows(E("t1", adjusted=0.0, unclamped=None, feedbacks=[down("k1")]),
                      E("t2", adjusted=0.0, unclamped=-5.0, feedbacks=[down("k2")]))
        self.assertEqual([r.trace_id for r in result], ["t2", "t1"])

    def test_td13_same_scores_order_by_trace_id(self) -> None:
        result = rows(E("t2", adjusted=3.0, unclamped=3.0, feedbacks=[down("k2")]),
                      E("t1", adjusted=3.0, unclamped=3.0, feedbacks=[down("k1")]))
        self.assertEqual([r.trace_id for r in result], ["t1", "t2"])

    def test_td14_row_carries_judge_scoring_as_is(self) -> None:
        result = rows(E("t1", d(11, 20), adjusted=2.0, unclamped=2.0, feedbacks=[down("k1")], message_id="m-x",
                        qc_scores={"QC-01": 2.0}, qc_reasons={"QC-01": "根拠が無い"}))
        row = result[0]
        self.assertEqual(row.target_date, d(11, 20))
        self.assertEqual(row.message_id, "m-x")
        self.assertEqual(row.adjusted_score, 2.0)
        self.assertEqual(row.adjusted_score_unclamped, 2.0)
        self.assertIs(row.hard_gate_triggered, False)
        self.assertEqual(row.qc_scores["QC-01"], 2.0)
        self.assertEqual(row.qc_reasons["QC-01"], "根拠が無い")

    def test_td24_hard_gate_row_carries_flag_and_none(self) -> None:
        result = rows(E("t1", adjusted=0.0, unclamped=None, feedbacks=[down("k1")],
                        qc_scores={"QC-01": 0.0}, qc_reasons={"QC-01": "事実と異なる"}))
        row = result[0]
        self.assertEqual(row.adjusted_score, 0.0)
        self.assertIsNone(row.adjusted_score_unclamped)
        self.assertIs(row.hard_gate_triggered, True)
        self.assertEqual(row.qc_scores["QC-01"], 0.0)
        self.assertEqual(row.qc_reasons["QC-01"], "事実と異なる")

    def test_td22_row_carries_evaluation_product_id(self) -> None:
        # レポート生成が、ほかの入力と同じプロダクトかを確かめるため（D-74）
        result = rows(E("t1", feedbacks=[down("k1")], product_id="product_b"))
        self.assertEqual([(r.trace_id, r.product_id) for r in result], [("t1", "product_b")])


class ThumbsDownSharedRowsTest(unittest.TestCase):
    def test_td18_same_thumbs_down_on_two_rows_gives_2_on_each(self) -> None:
        result = rows(E("t1", message_id="m1", feedbacks=[down("k1")]),
                      E("t2", message_id="m1", feedbacks=[down("k1")]))
        self.assertEqual([r.shared_feedback_rows for r in result], [2, 2])

    def test_td19_rows_outside_period_are_not_counted(self) -> None:
        result = rows(E("t1", d(11, 26), message_id="m1", feedbacks=[down("k1")]),
                      E("t2", d(11, 12), message_id="m1", feedbacks=[down("k1")]))
        self.assertEqual([(r.trace_id, r.shared_feedback_rows) for r in result], [("t1", 1)])

    def test_td20_down_then_up_on_same_day_is_not_listed(self) -> None:
        result = rows(E("t1", message_id="m1", feedbacks=[down("k1", "A", JST_26_0900), up("u1", JST_26_1000)]),
                      E("t2", message_id="m1", feedbacks=[down("k1", "A", JST_26_0900), up("u1", JST_26_1000)]))
        self.assertEqual(result, ())

    def test_td21_duplicate_key_on_same_row_counts_rows(self) -> None:
        result = rows(E("t1", feedbacks=[down("k1", "A"), down("k1", "A")]))
        self.assertEqual(result[0].shared_feedback_rows, 1)



class ThumbsDownRowImmutabilityTest(unittest.TestCase):
    def test_im09_qc_mappings_cannot_be_assigned_or_deleted(self) -> None:
        row = rows(E("t1", feedbacks=[down("k1")], qc_scores={"QC-01": 2.0}, qc_reasons={"QC-01": "根拠が無い"}))[0]
        for name in ("qc_scores", "qc_reasons"):
            mapping = getattr(row, name)
            with self.subTest(name=name, op="assign"), self.assertRaises(TypeError):
                mapping["QC-01"] = None  # type: ignore[index]
            with self.subTest(name=name, op="delete"), self.assertRaises(TypeError):
                del mapping["QC-01"]  # type: ignore[attr-defined]

    def test_im10_changing_source_dicts_does_not_affect_row(self) -> None:
        qc_scores: dict[str, float | None] = {"QC-01": 2.0}
        qc_reasons: dict[str, str | None] = {"QC-01": "根拠が無い"}
        row = ThumbsDownRow(
            target_date=END, product_id="product_a", trace_id="t1", message_id="m-t1",
            adjusted_score=2.0, adjusted_score_unclamped=2.0, hard_gate_triggered=False,
            qc_scores=qc_scores, qc_reasons=qc_reasons, comments=(), shared_feedback_rows=1,
        )
        qc_scores["QC-01"] = 0.0
        qc_reasons["QC-02"] = "後から足した"
        self.assertEqual(dict(row.qc_scores), {"QC-01": 2.0})
        self.assertEqual(dict(row.qc_reasons), {"QC-01": "根拠が無い"})


if __name__ == "__main__":
    unittest.main()
