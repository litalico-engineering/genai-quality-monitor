"""レポート生成（設計 3-11）。中身だけを組み立て、形式（Markdown・CSV）は ReportWriter が決める。

表に入れる数は、判定で比べたのと同じ Decimal を小数第2位に丸めた値にする（float に戻さない:
D-53・D-72）。criteria は CriterionResult の比べた値、benchmark_runs は run_degraded と同じ
round_decimal_for_compare で丸めた平均、daily_trend は検知と同じ式（decimal_mean・decimal_percent）。
率は百分率。日付・日時・件数・真偽・文字列はそのまま。書式（桁の表し方）は ReportWriter の仕事。
固定の文言は、benchmark_runs の2つの列見出し（D-50）・注記・「版の境目」・判定の言葉だけ。
ほかの列見出しは見せ方なので固定しない。
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from .benchmark import summarize_runs
from .errors import CoreInputError, CoreInputErrorCode
from .models import (
    Alert,
    AlertKind,
    BenchmarkKind,
    BenchmarkSummary,
    CriterionResult,
    CriterionStatus,
    DailyReportInput,
    DayStats,
    Report,
    ReportTable,
    ThumbsDownRow,
)
from .rounding import decimal_mean, decimal_percent, round_decimal_for_compare
from .timeutil import target_date_jst

DECIDING_HEADER = "平均差分（調整後・判定に使う）"
REFERENCE_HEADER = "フラットの平均差分（参考）"
JUDGE_CHANGE_NOTE = "架空の Judge による経路確認で、値に意味はない"
VERSION_BOUNDARY = "版の境目"

_SEPARATOR = "、"
_CRITERION_ORDER = tuple(AlertKind)  # ①〜④ の順
_CRITERION_LABELS = {
    AlertKind.BELOW_FLOOR: "① below_floor",
    AlertKind.GRADUAL_DECLINE: "② gradual_decline",
    AlertKind.SUDDEN_DROP: "③ sudden_drop",
    AlertKind.HARD_GATE_SPIKE: "④ hard_gate_spike",
}
_JUDGEMENTS = {
    CriterionStatus.FIRED: "発火",
    CriterionStatus.NOT_FIRED: "発火しない",
    CriterionStatus.SKIPPED: "スキップ",
}


def build_daily_report(inp: DailyReportInput) -> Report:
    """1プロダクト・1日分のレポートの中身を組み立てる。"""
    _ensure_same_product(inp)
    _ensure_same_base_date(inp)
    _ensure_in_windows(inp)
    agg = inp.aggregate
    fired = sum(1 for c in inp.detection.criteria if c.status is CriterionStatus.FIRED)
    summaries = summarize_runs(inp.benchmark_results, inp.detection_config.degrade_threshold)
    return Report(
        title=f"品質レポート {inp.product_id} {inp.base_date.isoformat()}",
        target_date=inp.base_date,
        summary=(
            f"発火した基準: {fired} / {len(inp.detection.criteria)}",
            f"[A] の評価件数: {agg.a.eval_count}",
            f"[A] の人間評価の件数: {agg.a.feedback_count}",
        ),
        alerts=inp.detection.alerts,
        tables=(
            _criteria_table(inp.detection.criteria),
            _daily_trend_table(agg.days, inp.alert_history, 2 * inp.detection_config.window_days),
            _thumbs_down_table(inp.thumbs_down_rows),
            _benchmark_runs_table(summaries, inp.detection_config.benchmark_report_days),
        ),
        product_id=inp.product_id,
    )


def _ensure_same_product(inp: DailyReportInput) -> None:
    """すべての入力が同じプロダクトか。呼び出し側は保証しない（P8・D-74）。

    集計 → 検知結果 → アラート履歴 → thumbs_down → 回帰結果 の順に、最初に違ったものを投げる
    （集計を先に見るのは D-25 R2 のまま）。文言には違った入力の名前を書く。
    """
    sources: tuple[tuple[str, Iterable[str | None]], ...] = (
        ("集計", (inp.aggregate.product_id,)),
        ("検知結果", (inp.detection.product_id,)),
        ("アラート履歴", (a.product_id for a in inp.alert_history)),
        ("thumbs_down", (r.product_id for r in inp.thumbs_down_rows)),
        ("回帰結果", (r.product_id for r in inp.benchmark_results)),
    )
    for name, actuals in sources:
        for actual in actuals:
            if actual != inp.product_id:
                raise CoreInputError(
                    CoreInputErrorCode.PRODUCT_MISMATCH,
                    expected=inp.product_id,
                    actual=actual,
                    message=f"product_id が一致しません（レポート: {inp.product_id}, {name}: {actual}）",
                )


def _ensure_same_base_date(inp: DailyReportInput) -> None:
    """集計 → 検知結果 の基準日が、レポートの基準日と同じか（D-74）。"""
    for name, actual in (("集計", inp.aggregate.base_date), ("検知結果", inp.detection.base_date)):
        if actual != inp.base_date:
            raise CoreInputError(
                CoreInputErrorCode.BASE_DATE_MISMATCH,
                expected=inp.base_date,
                actual=actual,
                message=f"基準日が一致しません（レポート: {inp.base_date.isoformat()}, {name}: {actual.isoformat()}）",
            )


def _ensure_in_windows(inp: DailyReportInput) -> None:
    """複数日にまたがる入力の日付が、main が読む期間（3-13-4）の中か（D-74）。

    アラート履歴・thumbs_down は日別推移の期間、回帰結果は実行日時の JST の日付が回帰の期間。
    アラート履歴 → thumbs_down → 回帰結果 の順に、最初に外れたものを投げる。
    """
    cfg = inp.detection_config
    trend = _window(inp.base_date, 2 * cfg.window_days)
    runs = _window(inp.base_date, cfg.benchmark_report_days)
    sources: tuple[tuple[str, tuple[date, date], Iterable[date]], ...] = (
        ("アラート履歴", trend, (a.target_date for a in inp.alert_history)),
        ("thumbs_down", trend, (r.target_date for r in inp.thumbs_down_rows)),
        ("回帰結果", runs, (target_date_jst(r.executed_at_utc) for r in inp.benchmark_results)),
    )
    for name, (first, last), days in sources:
        for day in days:
            if not first <= day <= last:
                raise CoreInputError(
                    CoreInputErrorCode.OUT_OF_WINDOW,
                    expected=(first, last),
                    actual=day,
                    message=(
                        f"{name}の日付が期間の外です"
                        f"（期間: {first.isoformat()}〜{last.isoformat()}, 日付: {day.isoformat()}）"
                    ),
                )


def _window(base_date: date, days: int) -> tuple[date, date]:
    """基準日を含めて days 日の期間（両端を含む）。"""
    return base_date - timedelta(days=days - 1), base_date


def _criteria_table(criteria: Sequence[CriterionResult]) -> ReportTable:
    columns = ("基準", "判定", "値", "閾値")
    rows = tuple(
        {
            "基準": _CRITERION_LABELS[c.kind],
            "判定": _JUDGEMENTS[c.status],
            "値": c.compared_value,
            "閾値": c.compared_threshold,
        }
        for c in sorted(criteria, key=lambda c: _CRITERION_ORDER.index(c.kind))
    )
    return _table(name="criteria", title="劣化検知の基準", columns=columns, rows=rows)


def _daily_trend_table(days: Sequence[DayStats], history: Sequence[Alert], span_days: int) -> ReportTable:
    """span_days は表の日数（2×window_days）。title の日数は Config から出す（D-75）。"""
    qc_ids = sorted({qc_id for day in days for qc_id in day.qc_count})
    qc_columns = {qc_id: f"{qc_id} の平均" for qc_id in qc_ids}
    columns = (
        "日付", "日次スコア", "有効件数", "即0点率", "人間bad率", "人間評価の件数",
        *qc_columns.values(),
        "Config の版", "版の変化", "アラート",
    )

    rows = []
    previous_versions: tuple[str, ...] | None = None  # 評価のある直近の前の日の版
    for day in days:
        boundary = bool(day.config_versions) and previous_versions is not None and day.config_versions != previous_versions
        if day.config_versions:  # 0件の日は飛ばす（D-49）
            previous_versions = day.config_versions
        row: dict[str, Any] = {
            "日付": day.date,
            "日次スコア": _average(day.score_sum, day.eval_count),
            "有効件数": day.eval_count,
            "即0点率": _percent(day.hard_gate_count, day.eval_count),
            "人間bad率": _percent(day.thumbs_down_count, day.feedback_count),
            "人間評価の件数": day.feedback_count,
        }
        for qc_id, column in qc_columns.items():
            row[column] = _average(day.qc_score_sum.get(qc_id, 0.0), day.qc_count.get(qc_id, 0))
        row["Config の版"] = _SEPARATOR.join(day.config_versions)
        row["版の変化"] = VERSION_BOUNDARY if boundary else ""
        row["アラート"] = _alerts_on(day, history)
        rows.append(row)
    return _table(
        name="daily_trend", title=f"日別の推移（直近{span_days}日）", columns=columns, rows=tuple(rows)
    )


def _alerts_on(day: DayStats, history: Sequence[Alert]) -> str:
    """その日に発火したアラートを、履歴の並びに関係なく①〜④の順でつなぐ（D-25 R3）。"""
    kinds = {a.kind for a in history if a.target_date == day.date}
    return _SEPARATOR.join(k.value for k in _CRITERION_ORDER if k in kinds)


def _thumbs_down_table(td_rows: Sequence[ThumbsDownRow]) -> ReportTable:
    qc_ids = sorted({qc_id for r in td_rows for qc_id in (*r.qc_scores, *r.qc_reasons)})
    qc_columns = [(qc_id, f"{qc_id} のスコア", f"{qc_id} の判定理由") for qc_id in qc_ids]
    columns = (
        "日付", "trace_id", "調整後スコア", "止める前の値", "即0点",
        *(c for _, score, reason in qc_columns for c in (score, reason)),
        "コメント", "同じ人間評価が付いた行数",
    )
    rows = []
    for r in td_rows:
        row: dict[str, Any] = {
            "日付": r.target_date,
            "trace_id": r.trace_id,
            "調整後スコア": _score(r.adjusted_score),
            "止める前の値": _score(r.adjusted_score_unclamped),
            "即0点": r.hard_gate_triggered,
        }
        for qc_id, score, reason in qc_columns:
            row[score] = _score(r.qc_scores.get(qc_id))
            row[reason] = r.qc_reasons.get(qc_id)
        row["コメント"] = " / ".join(r.comments)
        row["同じ人間評価が付いた行数"] = r.shared_feedback_rows
        rows.append(row)
    return _table(name="thumbs_down", title="thumbs_down が付いた評価", columns=columns, rows=tuple(rows))


def _benchmark_runs_table(summaries: Sequence[BenchmarkSummary], report_days: int) -> ReportTable:
    """report_days は benchmark_report_days。title の日数は Config から出す（D-75）。"""
    columns = (
        "実行日時", "run_id", "種類", "版", "Judge の版", "件数",
        DECIDING_HEADER, REFERENCE_HEADER,
        "デグレ件数", "デグレか", "注記",
    )
    rows = tuple(
        {
            "実行日時": s.executed_at_utc,
            "run_id": s.run_id,
            "種類": s.kind.value,
            "版": f"{_SEPARATOR.join(s.base_config_versions)} → {s.new_config_version}",
            "Judge の版": _judge_version(s),
            "件数": s.count,
            DECIDING_HEADER: round_decimal_for_compare(s.mean_diff),  # run_degraded と同じ丸め
            REFERENCE_HEADER: round_decimal_for_compare(s.mean_flat_diff),
            "デグレ件数": s.degraded_count,
            "デグレか": s.run_degraded,
            "注記": JUDGE_CHANGE_NOTE if s.kind is BenchmarkKind.JUDGE_CHANGE else "",
        }
        for s in summaries
    )
    return _table(
        name="benchmark_runs", title=f"回帰の実行（直近{report_days}日）", columns=columns, rows=rows
    )


def _judge_version(s: BenchmarkSummary) -> str:
    """judge_change の行だけ「モデル / プロンプト版」。config_change は空（D-73）。"""
    if s.kind is not BenchmarkKind.JUDGE_CHANGE:
        return ""
    return f"{s.new_judge_model_id} / {s.new_judge_prompt_version}"


def _average(total: float, count: int) -> Decimal | None:
    """合計 ÷ 件数を検知と同じ式で出して丸める。件数0なら None（P7・D-54・D-72）。"""
    return None if count == 0 else round_decimal_for_compare(decimal_mean(total, count))


def _percent(part: int, whole: int) -> Decimal | None:
    """件数から百分率を出して丸める。小数の率に 100 を掛けない。分母0なら None（P7・D-24）。"""
    return None if whole == 0 else round_decimal_for_compare(decimal_percent(part, whole))


def _score(value: float | None) -> Decimal | None:
    """保存されたスコアを10進のまま丸める（D-53）。"""
    return None if value is None else round_decimal_for_compare(Decimal(str(value)))


def _table(name: str, title: str, columns: tuple[str, ...], rows: Iterable[Mapping[str, Any]]) -> ReportTable:
    """行を写して MappingProxyType で包み、書き換えられないようにする（P2・D-77）。"""
    return ReportTable(
        name=name, title=title, columns=columns, rows=tuple(MappingProxyType(dict(row)) for row in rows)
    )
