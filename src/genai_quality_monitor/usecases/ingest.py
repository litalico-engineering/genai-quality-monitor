"""取り込み → スコア算出の main（設計 D-19）。

契約検証を通った生イベントを、対話ログ → フィードバック → Judge 評価 の順に取り込む。
評価に回答側モデルの情報を付けるため、この順にする。Judge 評価は Core の score_one で採点し、
評価とベンチマーク用のプールに保存する。算出エラーは記録して残りを続ける（D-10）。

取り込む前に、3種を trace_id で結べるかを確かめる（D-98）。trace_id は中身を解釈しない一意なキーとして扱い、
結ぶ相手はこの実行の llm_invocation と ContentStore（前の実行までの分）。結べない行・食い違う行は落として
linkage_rejected に理由を残す。何度確かめても結果が変わらないものは台帳に載せ、次の実行で繰り返さない。
回答がまだ届いていないだけかもしれないもの（結べない）は台帳に載せず、次の実行で確かめ直す。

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
from ..ports.content_store import ContentStore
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
    linkage_rejected: list[str] = field(default_factory=list)  # "読み込み元 理由"（D-98）
    feedback_without_evaluation: int = 0  # この実行で保存した人間評価のうち、実行の終わりに評価が無い件（F11・D-34）


@dataclass(frozen=True)
class _Problem:
    reason: str
    final: bool  # True なら台帳に載せる（何度確かめても結果が変わらない）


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
    contents: ContentStore,
    on_invocation: Callable[[Payload], None] | None = None,
) -> IngestResult:
    result = IngestResult()
    answers = _Answers(contents)
    judged: set[str] = set()
    saved_feedbacks: list[tuple[str, str]] = []
    for etype in INGEST_ORDER:
        events = list(source.read(etype))
        result.source_rejected += len(source.rejected)
        for ev in events:
            if ledger.is_ingested(ev.idempotency_key):
                result.duplicates += 1
                continue
            p = ev.payload
            problem = _check_linkage(etype, p, answers, evaluations, judged)
            if problem is not None:
                result.linkage_rejected.append(f"{ev.source} {problem.reason}")
                if problem.final:
                    ledger.mark_ingested(ev.idempotency_key, ev.event_type)
                continue
            # 台帳には保存が終わってから載せる。採点に失敗した評価は載せず、Config を直して
            # やり直せば取り込めるようにする（F3）
            if etype == EventType.LLM_INVOCATION:
                answers.add(content_record_from_invocation(p))
                if on_invocation is not None:
                    on_invocation(p)
            elif etype == EventType.FEEDBACK:
                _save_feedback(feedbacks, ev.idempotency_key, p)
                saved_feedbacks.append((p["identity"]["product_id"], p["identity"]["message_id"]))
            else:
                judged.add(p["trace_id"])
                if not _score(evaluations, benchmark, scoring, ev.idempotency_key, p, answers, result):
                    continue
            ledger.mark_ingested(ev.idempotency_key, ev.event_type)
            result.ingested[etype] = result.ingested.get(etype, 0) + 1
    # 評価をすべて保存した後に見る。同じ実行で後から来た評価にも結べるため（F11・D-34）
    result.feedback_without_evaluation = sum(
        1 for product_id, message_id in saved_feedbacks
        if not evaluations.exists_for_message(product_id, message_id)
    )
    return result


class _Answers:
    """結ぶ相手の回答（llm_invocation）。この実行で読んだ分を先に見て、無ければ ContentStore を引く。"""

    def __init__(self, contents: ContentStore) -> None:
        self._contents = contents
        self._by_trace: dict[str, ContentRecord] = {}
        self._by_message: dict[tuple[str, str | None], ContentRecord] = {}

    def add(self, c: ContentRecord) -> None:
        self._by_trace[c.trace_id] = c
        self._by_message.setdefault((c.product_id, c.message_id), c)

    def by_trace(self, trace_id: str) -> ContentRecord | None:
        return self._by_trace.get(trace_id) or self._contents.get(trace_id)

    def by_message(self, product_id: str, message_id: str) -> ContentRecord | None:
        return self._by_message.get((product_id, message_id)) or self._contents.find_by_message(product_id, message_id)


def _check_linkage(
    etype: str, p: Payload, answers: _Answers, evaluations: EvaluationRepository, judged: set[str],
) -> _Problem | None:
    """3種を trace_id で結べるか、結んだ相手と食い違わないか（D-98）。問題が無ければ None。"""
    if etype == EventType.LLM_INVOCATION:
        c = content_record_from_invocation(p)
        first = answers.by_trace(c.trace_id)
        if first is not None and first.timestamp_utc != c.timestamp_utc:
            return _Problem(f"同じ trace_id の llm_invocation が先に届いています（trace_id: {c.trace_id}）", True)
        return None

    if etype == EventType.JUDGE_RESULT:
        trace_id, product_id, message_id = p["trace_id"], p["product_id"], p["message_id"]
        answer = answers.by_trace(trace_id)
        if answer is None:
            return _Problem(f"結べる llm_invocation がありません（trace_id: {trace_id}）", False)
        mismatch = _id_mismatch(answer, product_id, message_id)
        if mismatch is not None:
            return mismatch
        if trace_id in judged or evaluations.get(trace_id) is not None:
            return _Problem(f"同じ trace_id の judge_result が先に届いています（trace_id: {trace_id}）", True)
        return None

    identity = p["identity"]
    trace_id, product_id, message_id = identity.get("trace_id"), identity["product_id"], identity["message_id"]
    if trace_id:
        answer = answers.by_trace(trace_id)
        if answer is None:
            return _Problem(f"結べる llm_invocation がありません（trace_id: {trace_id}）", False)
        mismatch = _id_mismatch(answer, product_id, message_id)
        if mismatch is not None:
            return mismatch
    else:
        answer = answers.by_message(product_id, message_id)
        if answer is None:
            return _Problem(
                f"結べる llm_invocation がありません（product_id: {product_id}, message_id: {message_id}）", False)
    feedback_day = target_date_jst(parse_utc(p["timestamp"]))
    if feedback_day != answer.target_date_jst:
        return _Problem(
            f"回答の日と違う日の feedback です（回答: {answer.target_date_jst.isoformat()}, "
            f"feedback: {feedback_day.isoformat()}, trace_id: {answer.trace_id}）", True)
    return None


def _id_mismatch(answer: ContentRecord, product_id: str, message_id: str | None) -> _Problem | None:
    """結んだ回答と product_id・message_id が同じか。値は identity（judge_result は直下）から取る。"""
    for name, mine, theirs in (("product_id", product_id, answer.product_id),
                               ("message_id", message_id, answer.message_id)):
        if mine != theirs:
            return _Problem(
                f"{name} が llm_invocation と違います（trace_id: {answer.trace_id}, "
                f"llm_invocation: {theirs}, この行: {mine}）", True)
    return None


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
    answers: _Answers,
    result: IngestResult,
) -> bool:
    """採点して保存できたら True。採点に失敗したら記録して False（台帳に載せない: F3）。"""
    raw = parse_judge_result(p)
    outcome = score_one(raw, resolve_product_config(scoring, raw.product_id))
    if isinstance(outcome, ScoringError):
        result.scoring_errors.append(f"{outcome.trace_id} {outcome.kind} {outcome.detail}")
        return False
    answer = answers.by_trace(raw.trace_id)  # 結べることは _check_linkage で確かめ済み
    ts = answer.timestamp_utc if answer else raw.evaluated_at_utc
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
        model_id=answer.model_id if answer else None,
        prompt_version=answer.prompt_version if answer else None,
    )
    evaluations.save(record)
    benchmark.save_pool_entry(BenchmarkPoolEntry(
        trace_id=record.trace_id, message_id=record.message_id, product_id=record.product_id,
        target_date_jst=record.target_date_jst, stored_at_utc=raw.evaluated_at_utc,
        base_adjusted_score=r.adjusted_score, base_flat_score=r.flat_score, base_qc_scores=qc_scores,
        config_version=outcome.config_version, model_id=record.model_id, prompt_version=record.prompt_version,
    ))
    result.scored += 1
    return True
