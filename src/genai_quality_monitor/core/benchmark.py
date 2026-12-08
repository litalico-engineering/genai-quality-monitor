"""ベンチマーク検証（設計 3-9）。基準スコアと新スコアを並べ、デグレを判定する。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Sequence

from .errors import CoreInputError, CoreInputErrorCode
from .models import (
    BenchmarkKind,
    BenchmarkPoolEntry,
    BenchmarkRunResult,
    BenchmarkSummary,
    RunContext,
    ScoredJudgement,
)
from .rounding import diff_for_compare, round_decimal_for_compare, round_for_compare

# 1つの run_id の中でそろっているはずの項目。混ざっていたら、この順で最初の1つを報告する（D-24・D-70）。
_RUN_FIELDS = ("kind", "new_config_version", "executed_at_utc", "new_judge_model_id", "new_judge_prompt_version")


def compare_with_baseline(
    entry: BenchmarkPoolEntry, scored: ScoredJudgement, ctx: RunContext
) -> BenchmarkRunResult:
    """テストセットの1件の基準スコアと新スコアを並べる。差は diff_for_compare で取る。

    確かめる順は trace_id → product_id → kind と Judge の版。product_id はテストセットから取る（D-51）。
    Judge の版は judge_change では両方必須、config_change では指定できない（D-24・D-71）。
    """
    if entry.trace_id != scored.trace_id:
        raise CoreInputError(
            CoreInputErrorCode.TRACE_ID_MISMATCH,
            expected=entry.trace_id,
            actual=scored.trace_id,
            message=f"trace_id が一致しません（テストセット: {entry.trace_id}, 新スコア: {scored.trace_id}）",
        )
    if entry.product_id != scored.product_id:
        raise CoreInputError(
            CoreInputErrorCode.PRODUCT_MISMATCH,
            expected=entry.product_id,
            actual=scored.product_id,
            message=f"product_id が一致しません（テストセット: {entry.product_id}, 新スコア: {scored.product_id}）",
        )
    judge_versions = (ctx.new_judge_model_id, ctx.new_judge_prompt_version)
    is_judge_change = ctx.kind is BenchmarkKind.JUDGE_CHANGE
    model, prompt = (_or_nashi(v) for v in judge_versions)
    if not is_judge_change and any(v is not None for v in judge_versions):
        raise CoreInputError(
            CoreInputErrorCode.KIND_CONTEXT_MISMATCH,
            expected=None,
            actual=judge_versions,
            message=f"config_change では Judge の版を指定できません（モデル: {model}, プロンプト: {prompt}）",
        )
    if is_judge_change and any(v is None for v in judge_versions):
        # どの Judge で評価したかが記録に残らなくなるので、片方でも欠けていれば誤り（D-71）
        raise CoreInputError(
            CoreInputErrorCode.KIND_CONTEXT_MISMATCH,
            expected=None,
            actual=judge_versions,
            message=f"judge_change では Judge の版が必要です（モデル: {model}, プロンプト: {prompt}）",
        )

    result = scored.result
    return BenchmarkRunResult(
        run_id=ctx.run_id,
        trace_id=entry.trace_id,
        product_id=entry.product_id,
        kind=ctx.kind,
        executed_at_utc=ctx.executed_at_utc,
        base_adjusted_score=entry.base_adjusted_score,
        new_adjusted_score=result.adjusted_score,
        base_flat_score=entry.base_flat_score,
        new_flat_score=result.flat_score,
        diff=diff_for_compare(result.adjusted_score, entry.base_adjusted_score),
        flat_diff=diff_for_compare(result.flat_score, entry.base_flat_score),
        base_config_version=entry.config_version,
        new_config_version=scored.config_version,
        new_judge_model_id=ctx.new_judge_model_id if is_judge_change else None,
        new_judge_prompt_version=ctx.new_judge_prompt_version if is_judge_change else None,
    )


def is_degraded(diff: float, threshold: float) -> bool:
    """round_for_compare(diff) <= threshold ならデグレ。判定には調整後の差だけを使う（D-30）。"""
    return round_for_compare(diff) <= threshold


def summarize_runs(
    results: Sequence[BenchmarkRunResult], threshold: float
) -> tuple[BenchmarkSummary, ...]:
    """回帰結果を run_id × product_id ごとにまとめる。

    同じ実行・同じプロダクトなら、渡した範囲に関わらず同じ判定になる（D-14・D-33）。
    並びは 実行日時の新しい順 → run_id の昇順 → product_id の昇順。
    """
    by_run: dict[str, list[BenchmarkRunResult]] = {}
    for r in results:
        by_run.setdefault(r.run_id, []).append(r)
    for run_id, run_results in by_run.items():
        _ensure_consistent_run(run_id, run_results)

    groups: dict[tuple[str, str], list[BenchmarkRunResult]] = {}
    for r in results:
        groups.setdefault((r.run_id, r.product_id), []).append(r)
    summaries = [_summarize(group, threshold) for group in groups.values()]
    summaries.sort(key=lambda s: (s.run_id, s.product_id))
    summaries.sort(key=lambda s: s.executed_at_utc, reverse=True)
    return tuple(summaries)


def _summarize(group: list[BenchmarkRunResult], threshold: float) -> BenchmarkSummary:
    first = group[0]
    mean_diff = _mean([r.diff for r in group])
    mean_flat_diff = _mean([r.flat_diff for r in group])
    return BenchmarkSummary(
        run_id=first.run_id,
        product_id=first.product_id,
        kind=first.kind,
        executed_at_utc=first.executed_at_utc,
        base_config_versions=tuple(sorted({r.base_config_version for r in group})),
        new_config_version=first.new_config_version,
        new_judge_model_id=first.new_judge_model_id,
        new_judge_prompt_version=first.new_judge_prompt_version,
        count=len(group),
        mean_diff=mean_diff,
        mean_flat_diff=mean_flat_diff,
        degraded_count=sum(1 for r in group if is_degraded(r.diff, threshold)),
        run_degraded=round_decimal_for_compare(mean_diff) <= Decimal(str(threshold)),
    )


def _mean(values: list[float]) -> Decimal:
    """10進で足して割り、Decimal のまま返す（D-54）。

    判定は float に戻さずに丸める（D-67・D-68）。グループは1件以上なので values は空でない。
    """
    return sum(Decimal(str(v)) for v in values) / len(values)


def _ensure_consistent_run(run_id: str, run_results: list[BenchmarkRunResult]) -> None:
    for field in _RUN_FIELDS:
        values = {getattr(r, field) for r in run_results}
        if len(values) > 1:
            ordered = tuple(sorted(values, key=lambda v: (v is None, "" if v is None else v)))
            shown = ", ".join(_or_nashi(v) for v in ordered)
            raise CoreInputError(
                CoreInputErrorCode.MIXED_RUN,
                expected=None,
                actual=ordered,
                message=f"1つの run_id に異なる {field} が混ざっています（run_id: {run_id}, 値: {shown}）",
            )


def _or_nashi(value: object) -> str:
    if value is None:
        return "なし"
    return value.isoformat() if isinstance(value, datetime) else str(value)
