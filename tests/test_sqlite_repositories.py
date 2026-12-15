from __future__ import annotations

import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

from genai_quality_monitor.adapters.mock import (
    SQLiteBenchmarkRepository,
    SQLiteContentStore,
    SQLiteEvaluationRepository,
    SQLiteFeedbackRepository,
    SQLiteIngestLedger,
    connect,
)
from genai_quality_monitor.core.models import ContentRecord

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
    def test_save_pool_entry_and_duplicate(self) -> None:
        conn = connect()
        repo = SQLiteBenchmarkRepository(conn)
        e = pool_entry("x", date(2026, 11, 23), model_id="m", prompt_version="p")
        self.assertTrue(repo.save_pool_entry(e))
        self.assertFalse(repo.save_pool_entry(e))  # 同じ trace_id は入れない
        rows = conn.execute("SELECT trace_id, model_id, prompt_version, target_date_jst FROM benchmark_pool").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("x", "m", "p", "2026-11-23")])


class ContentStoreTest(unittest.TestCase):
    def test_get_and_seed(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
