from __future__ import annotations

import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from genai_quality_monitor.adapters.mock import (
    SQLiteBenchmarkRepository,
    SQLiteContentStore,
    SQLiteEvaluationRepository,
    SQLiteFeedbackRepository,
    SQLiteIngestLedger,
    connect,
)
from genai_quality_monitor.core.models import BenchmarkKind, BenchmarkRunResult, ContentRecord

from .factories import evaluation, feedback, pool_entry


class ConnectTest(unittest.TestCase):
    def test_file_db_is_created_and_reconnect_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "nested" / "mock.sqlite3"
            conn = connect(path)
            SQLiteEvaluationRepository(conn).save(evaluation())
            conn.close()
            conn2 = connect(path)  # DDL を再実行しても既存データは残る
            self.assertIsNotNone(SQLiteEvaluationRepository(conn2).get(evaluation().trace_id))
            conn2.close()


class IngestLedgerTest(unittest.TestCase):
    def test_duplicate_hash_is_rejected(self) -> None:
        ledger = SQLiteIngestLedger(connect())
        self.assertFalse(ledger.is_ingested("h1"))
        self.assertTrue(ledger.mark_ingested("h1", "llm_invocation"))
        self.assertFalse(ledger.mark_ingested("h1", "llm_invocation"))
        self.assertTrue(ledger.is_ingested("h1"))


class EvaluationRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = SQLiteEvaluationRepository(connect())

    def test_round_trip_keeps_all_fields(self) -> None:
        rec = evaluation(
            adjusted_score=0.0,
            flat_score=0.0,
            hard_gate_triggered=True,
            adjusted_score_unclamped=None,
            flat_score_unclamped=None,
            qc_raw_labels={"QC-01": "critical", "QC-02": 5},
            qc_scores={"QC-01": 0.0, "QC-02": 4.0},
            qc_reasons={"QC-01": "事実と異なる", "QC-02": None},
            qc_eligible={"QC-01": True, "QC-02": False},
        )
        self.assertTrue(self.repo.save(rec))
        self.assertEqual(self.repo.get(rec.trace_id), rec)

    def test_round_trip_keeps_negative_unclamped_scores(self) -> None:
        rec = evaluation(
            adjusted_score=0.0, flat_score=0.0, adjusted_score_unclamped=-5.0, flat_score_unclamped=-2.5
        )
        self.assertTrue(self.repo.save(rec))
        got = self.repo.get(rec.trace_id)
        self.assertEqual((got.adjusted_score_unclamped, got.flat_score_unclamped), (-5.0, -2.5))

    def test_duplicate_trace_id_or_hash_is_not_saved(self) -> None:
        rec = evaluation()
        self.assertTrue(self.repo.save(rec))
        self.assertFalse(self.repo.save(replace(rec, idempotency_key="other")))
        self.assertFalse(self.repo.save(replace(rec, trace_id="other-trace")))

    def test_inconsistent_unclamped_scores_raise(self) -> None:
        # 止める前の値と、調整後・即0点の印が食い違う行は保存できない（D-92）
        cases = {
            "即0点なのに止める前の値がある": dict(
                adjusted_score=0.0, flat_score=0.0, hard_gate_triggered=True,
                adjusted_score_unclamped=-1.0, flat_score_unclamped=None),
            "即0点でないのに止める前の値が無い": dict(adjusted_score_unclamped=None, flat_score_unclamped=None),
            "フラットだけ止める前の値が無い": dict(flat_score_unclamped=None),
            "即0点なのに調整後が 0.0 でない": dict(
                adjusted_score=1.0, flat_score=0.0, hard_gate_triggered=True,
                adjusted_score_unclamped=None, flat_score_unclamped=None),
            "止める前の値が 4.0 を超える": dict(adjusted_score_unclamped=4.5),
            "0.0 で止めても調整後にならない": dict(adjusted_score=3.0, adjusted_score_unclamped=3.5),
            "負の値を止めても 0.0 にならない": dict(adjusted_score=0.5, adjusted_score_unclamped=-2.0),
            "フラットの止める前の値が食い違う": dict(flat_score=4.0, flat_score_unclamped=3.0),
            "止める前の値が NaN（SQLite では NULL になる）": dict(adjusted_score_unclamped=float("nan")),
        }
        for i, (name, overrides) in enumerate(cases.items()):
            with self.subTest(name):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.repo.save(evaluation(f"trace-{i}", **overrides))

    def test_out_of_range_score_raises(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.save(evaluation(adjusted_score=4.5))

    def test_new_qc_can_be_added_without_schema_change(self) -> None:
        rec = evaluation(qc_scores={"QC-01": 4.0, "QC-06": 2.0})
        self.repo.save(rec)
        self.assertEqual(self.repo.get(rec.trace_id).qc_scores["QC-06"], 2.0)

    def test_list_by_date_range_is_inclusive_and_filters_product(self) -> None:
        for i, d in enumerate([date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 12)]):
            self.repo.save(evaluation(f"t{i}", target_date_jst=d))
        self.repo.save(evaluation("other", product_id="product-b", target_date_jst=date(2026, 11, 10)))

        got = self.repo.list_by_date_range(date(2026, 11, 10), date(2026, 11, 11), "product-a")
        self.assertEqual([r.trace_id for r in got], ["t1", "t2"])
        self.assertEqual(len(self.repo.list_by_date_range(date(2026, 11, 10), date(2026, 11, 11))), 3)

    def test_get_missing_returns_none(self) -> None:
        self.assertIsNone(self.repo.get("nope"))


class FeedbackRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        conn = connect()
        self.evals = SQLiteEvaluationRepository(conn)
        self.repo = SQLiteFeedbackRepository(conn)

    def test_round_trip_and_duplicate(self) -> None:
        fb = feedback()
        self.assertTrue(self.repo.save(fb))
        self.assertFalse(self.repo.save(fb))
        self.assertEqual(
            list(self.repo.list_by_date_range(date(2026, 11, 11), date(2026, 11, 11))), [fb]
        )

    def test_invalid_rating_raises(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.save(feedback(rating="neutral"))

    def test_join_by_product_and_message_id(self) -> None:
        self.evals.save(evaluation("t1", message_id="msg-1"))
        self.evals.save(evaluation("t2", message_id="msg-2"))  # フィードバックなし
        self.evals.save(evaluation("t3", message_id=None))  # message_id なし
        self.evals.save(evaluation("t4", product_id="product-b", message_id="msg-1"))
        self.repo.save(feedback("fb-1", message_id="msg-1"))
        self.repo.save(feedback("fb-2", message_id="msg-1", rating="thumbs_up",
                                timestamp_utc=datetime(2026, 11, 13, tzinfo=timezone.utc),
                                target_date_jst=date(2026, 11, 13)))
        self.repo.save(feedback("fb-orphan", message_id="msg-unknown"))

        got = {
            j.evaluation.trace_id: [f.idempotency_key for f in j.feedbacks]
            for j in self.repo.list_evaluations_with_feedback(
                date(2026, 11, 11), date(2026, 11, 11), "product-a"
            )
        }
        # フィードバックの日付が評価日と違っても結合される
        self.assertEqual(got, {"t1": ["fb-1", "fb-2"], "t2": [], "t3": []})

    def test_join_returns_empty_when_no_evaluations(self) -> None:
        self.repo.save(feedback())
        self.assertEqual(
            list(self.repo.list_evaluations_with_feedback(date(2026, 11, 1), date(2026, 11, 30))), []
        )


class BenchmarkRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = SQLiteBenchmarkRepository(connect())
        self.as_of = date(2026, 11, 23)
        # 0〜99日前のデータを1件ずつ
        for i in range(100):
            self.repo.save_pool_entry(pool_entry(f"t{i:03d}", self.as_of - timedelta(days=i)))

    def test_round_trip_and_duplicate(self) -> None:
        e = pool_entry("x", self.as_of, model_id="m", prompt_version="p")
        self.assertTrue(self.repo.save_pool_entry(e))
        self.assertFalse(self.repo.save_pool_entry(e))
        self.assertIn(e, self.repo.sample_pool(200))

    def test_purge_keeps_last_90_days(self) -> None:
        cutoff = self.as_of - timedelta(days=89)
        self.assertEqual(self.repo.purge_before(cutoff), 10)
        remaining = self.repo.sample_pool(1000)
        self.assertEqual(len(remaining), 90)
        self.assertEqual(min(e.target_date_jst for e in remaining), cutoff)
        self.assertEqual(self.repo.purge_before(cutoff), 0)

    def test_sample_is_newest_first_and_filtered(self) -> None:
        self.repo.save_pool_entry(pool_entry("b-1", self.as_of, product_id="product-b"))
        got = self.repo.sample_pool(3, product_id="product-a")
        self.assertEqual([e.trace_id for e in got], ["t000", "t001", "t002"])
        since = self.as_of - timedelta(days=1)
        self.assertEqual(len(self.repo.sample_pool(100, since=since)), 3)
        with self.assertRaises(ValueError):
            self.repo.sample_pool(-1)

    def test_run_results(self) -> None:
        now = datetime(2026, 11, 24, 1, tzinfo=timezone.utc)
        r = BenchmarkRunResult(
            run_id="run-1", trace_id="t000", product_id="product-a",
            kind=BenchmarkKind.JUDGE_CHANGE, executed_at_utc=now,
            base_adjusted_score=3.5, new_adjusted_score=3.0, base_flat_score=3.6, new_flat_score=3.4,
            diff=-0.5, flat_diff=-0.2, base_config_version="v0", new_config_version="v1",
            new_judge_model_id="new-model", new_judge_prompt_version="p2",
        )
        self.repo.save_run_result(r)
        self.repo.save_run_result(replace(r, new_adjusted_score=2.5, diff=-1.0))  # 再実行で上書き
        got = self.repo.list_run_results("run-1")
        self.assertEqual(got, [replace(r, new_adjusted_score=2.5, diff=-1.0)])
        self.assertEqual(self.repo.list_run_results("run-x"), [])

    def test_config_change_run_result_keeps_null_judge_versions(self) -> None:
        now = datetime(2026, 11, 24, 1, tzinfo=timezone.utc)
        r = BenchmarkRunResult(
            run_id="run-2", trace_id="t001", product_id="product-a",
            kind=BenchmarkKind.CONFIG_CHANGE, executed_at_utc=now,
            base_adjusted_score=3.5, new_adjusted_score=3.2, base_flat_score=3.6, new_flat_score=3.6,
            diff=-0.3, flat_diff=0.0, base_config_version="v1", new_config_version="v2",
        )
        self.repo.save_run_result(r)
        self.assertEqual(self.repo.list_run_results("run-2"), [r])


    def test_run_results_between_uses_jst_date_and_product(self) -> None:
        # F6: 実行日時の JST の日付で、期間の両端を含めて絞る。別プロダクトは出ない
        def run(trace_id: str, executed_at: datetime, product_id: str = "product-a") -> BenchmarkRunResult:
            return BenchmarkRunResult(
                run_id=f"run-{trace_id}", trace_id=trace_id, product_id=product_id,
                kind=BenchmarkKind.JUDGE_CHANGE, executed_at_utc=executed_at,
                base_adjusted_score=3.5, new_adjusted_score=3.0, base_flat_score=3.6, new_flat_score=3.4,
                diff=-0.5, flat_diff=-0.2, base_config_version="v0", new_config_version="v1",
            )
        first, last = date(2026, 11, 20), date(2026, 11, 23)
        before = run("before", datetime(2026, 11, 19, 14, 59, 59, tzinfo=timezone.utc))  # JST 11/19 23:59:59
        on_first = run("first", datetime(2026, 11, 19, 15, 0, tzinfo=timezone.utc))      # JST 11/20 00:00
        on_last = run("last", datetime(2026, 11, 23, 14, 59, 59, 500000, tzinfo=timezone.utc))  # JST 11/23
        after = run("after", datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc))         # JST 11/24
        other = run("other", datetime(2026, 11, 21, 1, tzinfo=timezone.utc), product_id="product-b")
        for r in (on_last, after, before, other, on_first):
            self.repo.save_run_result(r)
        self.assertEqual(self.repo.list_run_results_between(first, last, "product-a"), [on_first, on_last])
        self.assertEqual(self.repo.list_run_results_between(first, last, "product-b"), [other])
        self.assertEqual(self.repo.list_run_results_between(first, last, "product-c"), [])


class RetentionTest(unittest.TestCase):
    """ADR 0001: メタデータ1年保持。"""

    def test_purge_evaluations_and_feedbacks_before_cutoff(self) -> None:
        conn = connect()
        evals, fbs = SQLiteEvaluationRepository(conn), SQLiteFeedbackRepository(conn)
        evals.save(evaluation("old", target_date_jst=date(2025, 11, 23)))
        evals.save(evaluation("new", target_date_jst=date(2025, 11, 24)))
        fbs.save(feedback("fb-old", target_date_jst=date(2025, 11, 23)))
        fbs.save(feedback("fb-new", target_date_jst=date(2025, 11, 24)))
        cutoff = date(2025, 11, 24)
        self.assertEqual(evals.purge_before(cutoff), 1)
        self.assertEqual(fbs.purge_before(cutoff), 1)
        self.assertIsNone(evals.get("old"))
        self.assertIsNotNone(evals.get("new"))
        self.assertEqual(len(fbs.list_by_date_range(date(2025, 1, 1), date(2026, 12, 31))), 1)


class ContentStoreTest(unittest.TestCase):
    def test_get_seed_and_expire(self) -> None:
        store = SQLiteContentStore(connect())
        rec = ContentRecord(
            trace_id="t1", product_id="product-a",
            timestamp_utc=datetime(2026, 8, 1, tzinfo=timezone.utc), target_date_jst=date(2026, 8, 1),
            message_id="msg-1", model_id="m", prompt_version="p", input_text="質問",
            output_text="回答", is_truncated=True,
        )
        self.assertIsNone(store.get("t1"))
        self.assertTrue(store.seed(rec))
        self.assertFalse(store.seed(rec))
        self.assertEqual(store.get("t1"), rec)
        self.assertEqual(store.expire_before(date(2026, 8, 2)), 1)  # TTL 切れ
        self.assertIsNone(store.get("t1"))


if __name__ == "__main__":
    unittest.main()
