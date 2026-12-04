"""テスト用のデータ生成ヘルパー。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone

from genai_quality_monitor.core.models import (
    BenchmarkPoolEntry,
    EvaluationRecord,
    FeedbackRecord,
)

QCS = ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")


def evaluation(trace_id: str = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B", **overrides) -> EvaluationRecord:
    base = EvaluationRecord(
        trace_id=trace_id,
        message_id="msg-1",
        product_id="product-a",
        idempotency_key=f"hash-{trace_id}",
        evaluated_at_utc=datetime(2026, 11, 10, 16, 30, tzinfo=timezone.utc),
        target_date_jst=date(2026, 11, 11),
        adjusted_score=4.0,
        flat_score=4.0,
        hard_gate_triggered=False,
        adjusted_score_unclamped=4.0,
        flat_score_unclamped=4.0,
        qc_raw_labels={qc: "OK" for qc in QCS},
        qc_scores={qc: 4.0 for qc in QCS},
        qc_reasons={qc: None for qc in QCS},
        qc_eligible={qc: True for qc in QCS},
        config_version="v1",
        judge_model_id="judge-model-x",
        judge_prompt_version="j1",
        model_id="answer-model-y",
        prompt_version="p1",
    )
    return replace(base, **overrides)


def feedback(idempotency_key: str = "fb-1", **overrides) -> FeedbackRecord:
    base = FeedbackRecord(
        idempotency_key=idempotency_key,
        product_id="product-a",
        message_id="msg-1",
        rating="thumbs_down",
        timestamp_utc=datetime(2026, 11, 10, 17, 0, tzinfo=timezone.utc),
        target_date_jst=date(2026, 11, 11),
        trace_id=None,
        comment="回答が的外れでした",
    )
    return replace(base, **overrides)


def pool_entry(trace_id: str, target: date, **overrides) -> BenchmarkPoolEntry:
    base = BenchmarkPoolEntry(
        trace_id=trace_id,
        product_id="product-a",
        target_date_jst=target,
        stored_at_utc=datetime(target.year, target.month, target.day, 3, tzinfo=timezone.utc),
        base_adjusted_score=3.5,
        base_flat_score=3.6,
        base_qc_scores={qc: 3.5 for qc in QCS},
        config_version="v1",
        message_id=f"msg-{trace_id}",
    )
    return replace(base, **overrides)
