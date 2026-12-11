"""ベンチマーク回帰（judge_change）の main（設計 3-13-5・D-95）。

テストセットの1件ずつ、本文を新しい Judge に送り、返ってきた生評価を最新の Config で採点して、
基準スコアと比べる。基準スコアは従来の Config のもの。最新の Config を省いたら従来の Config を両方に使う
（D-42 の動き。差分は Judge を変えた影響だけになる）。Judge の切り替えで出力形式が変わるときは、
新しい形式に合う最新の Config を渡す（このとき差分には Config を変えた影響も混ざる）。

保存済みの生評価の出力形式（F8）がまだ無いので、基準スコアは計算し直さない。テストセットの基準の版が
従来の Config の版と違う件は、スキップとして数える（D-95 の暫定）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from ..core.benchmark import compare_with_baseline
from ..core.conversion import resolve_product_config
from ..core.errors import ScoringError
from ..core.models import (
    BenchmarkKind,
    BenchmarkRunResult,
    DetectionConfig,
    JudgeRequest,
    ProductScoringConfig,
    RunContext,
    ScoringConfig,
)
from ..core.retention import pool_since
from ..core.scoring import score_one
from ..ports.benchmark_repository import BenchmarkRepository
from ..ports.content_store import ContentStore
from ..ports.judge_client import JudgeClient, JudgeUnavailableError

DEFAULT_SAMPLE_SIZE = 10


@dataclass
class BenchmarkResult:
    runs: list[BenchmarkRunResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # "本文なし: …" / "Judge 不可: …" / "基準の版が違う: …"
    scoring_errors: list[str] = field(default_factory=list)  # "trace_id kind detail"（ingest と同じ形）


def run_judge_change(
    pool: BenchmarkRepository,
    contents: ContentStore,
    judge: JudgeClient,
    base_scoring: ScoringConfig,
    new_scoring: ScoringConfig | None,
    *,
    run_id: str,
    executed_at_utc: datetime,
    detection: DetectionConfig,
    base_date: date,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
) -> BenchmarkResult:
    scoring = new_scoring or base_scoring
    configs: dict[str, ProductScoringConfig] = {}
    result = BenchmarkResult()
    for entry in pool.sample_pool(sample_size, since=pool_since(base_date, detection)):
        if entry.config_version != base_scoring.config_version:
            # 基準スコアを従来の Config で計算し直すには F8 が要る。それまではスキップ（D-95）
            result.skipped.append(f"基準の版が違う: {entry.trace_id}（テストセット: {entry.config_version}, "
                                  f"従来の Config: {base_scoring.config_version}）")
            continue
        content = contents.get(entry.trace_id)
        if content is None:
            result.skipped.append(f"本文なし: {entry.trace_id}")
            continue
        try:
            raw = judge.evaluate(JudgeRequest(entry.trace_id, entry.product_id,
                                              content.input_text, content.output_text, entry.message_id))
        except JudgeUnavailableError as e:
            result.skipped.append(f"Judge 不可: {e}")
            continue
        if entry.product_id not in configs:
            configs[entry.product_id] = resolve_product_config(scoring, entry.product_id)
        scored = score_one(raw, configs[entry.product_id])
        if isinstance(scored, ScoringError):
            result.scoring_errors.append(f"{scored.trace_id} {scored.kind} {scored.detail}")
            continue
        ctx = RunContext(run_id=run_id, kind=BenchmarkKind.JUDGE_CHANGE, executed_at_utc=executed_at_utc,
                         new_judge_model_id=raw.judge_model_id, new_judge_prompt_version=raw.judge_prompt_version)
        run = compare_with_baseline(entry, scored, ctx)
        pool.save_run_result(run)
        result.runs.append(run)
    return result
