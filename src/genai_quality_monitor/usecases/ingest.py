"""取り込み → スコア算出の main（設計 D-19）。

契約検証を通った生イベントを、対話ログ → フィードバック → Judge 評価 の順に取り込む。
評価に回答側モデルの情報を付けるため、この順にする。Judge 評価は Core の score_one で採点し、
評価とベンチマーク用のプールに保存する。算出エラーは記録して残りを続ける（D-10）。

本文（ContentStore）の持ち主は既存基盤で、本システムは書き込まない。モックで本文を置きたい
呼び出し側は on_invocation に渡す（content_record_from_invocation で ContentRecord にできる）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from ..core.conversion import resolve_product_config
from ..core.errors import ScoringError
from ..core.judge_result import parse_judge_result
from ..core.models import (
    BenchmarkPoolEntry,
    ContentRecord,
    EvaluationRecord,
    EventType,
    FeedbackRecord,
    ScoringConfig,
)
from ..core.scoring import score_one
from ..core.timeutil import parse_utc, target_date_jst
from ..ports.benchmark_repository import BenchmarkRepository
from ..ports.evaluation_repository import EvaluationRepository
from ..ports.event_source import EventSource
from ..ports.feedback_repository import FeedbackRepository
from ..ports.ingest_ledger import IngestLedger

Payload = Mapping[str, Any]
INGEST_ORDER = (EventType.LLM_INVOCATION, EventType.FEEDBACK, EventType.JUDGE_RESULT)


@dataclass
class IngestResult:
    source_rejected: int = 0
    ingested: dict[str, int] = field(default_factory=dict)
    duplicates: int = 0
    scored: int = 0
    scoring_errors: list[str] = field(default_factory=list)  # "trace_id kind detail"


def content_record_from_invocation(p: Payload) -> ContentRecord:
    ts = parse_utc(p["timestamp"])
    content = p.get("content") or {}
    return ContentRecord(
        trace_id=p["identity"]["trace_id"], product_id=p["identity"]["product_id"],
        message_id=p["identity"].get("message_id"), model_id=p["model"]["model_id"],
        prompt_version=p["model"].get("prompt_version"),
        input_text=content.get("input_text"), output_text=content.get("output_text"),
        is_truncated=bool(content.get("is_truncated", False)),
        timestamp_utc=ts, target_date_jst=target_date_jst(ts),
    )


def run_ingest(
    source: EventSource,
    ledger: IngestLedger,
    feedbacks: FeedbackRepository,
    evaluations: EvaluationRepository,
    benchmark: BenchmarkRepository,
    scoring: ScoringConfig,
    on_invocation: Callable[[Payload], None] | None = None,
) -> IngestResult:
    result = IngestResult()
    invocations: dict[str, Payload] = {}
    for etype in INGEST_ORDER:
        events = list(source.read(etype))
        result.source_rejected += len(source.rejected)
        for ev in events:
            if not ledger.mark_ingested(ev.idempotency_key, ev.event_type):
                result.duplicates += 1
                continue
            result.ingested[etype] = result.ingested.get(etype, 0) + 1
            p = ev.payload
            if etype == EventType.LLM_INVOCATION:
                invocations[p["identity"]["trace_id"]] = p
                if on_invocation is not None:
                    on_invocation(p)
            elif etype == EventType.FEEDBACK:
                _save_feedback(feedbacks, ev.idempotency_key, p)
            else:
                _score(evaluations, benchmark, scoring, ev.idempotency_key, p, invocations, result)
    return result


def _save_feedback(feedbacks: FeedbackRepository, key: str, p: Payload) -> None:
    ts = parse_utc(p["timestamp"])
    feedbacks.save(FeedbackRecord(
        idempotency_key=key, product_id=p["identity"]["product_id"],
        message_id=p["identity"]["message_id"], trace_id=p["identity"].get("trace_id"),
        rating=p["feedback"]["rating"], comment=p["feedback"].get("comment"),
        category=p["feedback"].get("category"), timestamp_utc=ts, target_date_jst=target_date_jst(ts),
    ))


def _score(
    evaluations: EvaluationRepository,
    benchmark: BenchmarkRepository,
    scoring: ScoringConfig,
    key: str,
    p: Payload,
    invocations: Mapping[str, Payload],
    result: IngestResult,
) -> None:
    raw = parse_judge_result(p)
    outcome = score_one(raw, resolve_product_config(scoring, raw.product_id))
    if isinstance(outcome, ScoringError):
        result.scoring_errors.append(f"{outcome.trace_id} {outcome.kind} {outcome.detail}")
        return
    inv = invocations.get(raw.trace_id, {})
    ts = parse_utc(inv["timestamp"]) if inv else raw.evaluated_at_utc
    qc_scores = {qc: s for qc, s in outcome.qc_scores.items() if s is not None}
    r = outcome.result
    record = EvaluationRecord(
        trace_id=raw.trace_id, message_id=raw.message_id, product_id=raw.product_id,
        idempotency_key=key, evaluated_at_utc=ts, target_date_jst=target_date_jst(ts),
        adjusted_score=r.adjusted_score, flat_score=r.flat_score, hard_gate_triggered=r.hard_gate_triggered,
        adjusted_score_unclamped=r.adjusted_score_unclamped, flat_score_unclamped=r.flat_score_unclamped,
        qc_raw_labels={qc: j.label for qc, j in raw.qc_results.items()}, qc_scores=qc_scores,
        qc_reasons={qc: j.reason for qc, j in raw.qc_results.items()}, qc_eligible=outcome.qc_eligible,
        config_version=outcome.config_version,
        judge_model_id=raw.judge_model_id, judge_prompt_version=raw.judge_prompt_version,
        model_id=inv.get("model", {}).get("model_id"),
        prompt_version=inv.get("model", {}).get("prompt_version"),
    )
    evaluations.save(record)
    benchmark.save_pool_entry(BenchmarkPoolEntry(
        trace_id=record.trace_id, message_id=record.message_id, product_id=record.product_id,
        target_date_jst=record.target_date_jst, stored_at_utc=raw.evaluated_at_utc,
        base_adjusted_score=r.adjusted_score, base_flat_score=r.flat_score, base_qc_scores=qc_scores,
        config_version=outcome.config_version, model_id=record.model_id, prompt_version=record.prompt_version,
    ))
    result.scored += 1
