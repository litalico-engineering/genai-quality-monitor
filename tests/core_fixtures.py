"""コアの単体テストで共通に使う前提（フィクスチャ）。

docs/test/unit_test_conversion_config.md 3章「共通の前提」の YAML-S・YAML-S5・YAML-D・
ScoringConfig-S・Config-A/B/B5/K/N・Raw-B と、
unit_test_scoring.md・unit_test_penalty_flat.md の「既定」（全 QC 算出対象・重み 1.0・スコア 4.0）と Config T・F、
unit_test_aggregation_detection.md の ev・evs・fb・day・agg、unit_test_benchmark_report.md の R(...)。
前提は値で定義する。ScoringConfig-S・Config-A/B/B5 が YAML-S・YAML-S5 を検証・合成した結果と
同じであることは test_conversion.py の CF-01〜CF-03 で確かめる。
生評価で「値が null」の QC は、今のパーサーと同じく QcJudgement(label=None) で表す。
"""

from __future__ import annotations

import itertools
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from genai_quality_monitor.core.errors import ScoringError, ScoringErrorKind
from genai_quality_monitor.core.models import (
    BenchmarkKind,
    BenchmarkRunResult,
    DailyAggregate,
    DayStats,
    EvaluationRecord,
    EvaluationWithFeedback,
    FeedbackRecord,
    ProductScoringConfig,
    QcJudgement,
    QcOverride,
    RawJudgeResult,
    ScoringConfig,
    WindowStats,
)

QC_IDS = ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")
TERNARY = {"OK": 4.0, "warning": 2.0, "critical": 0.0}
FIVE_LEVEL = {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0}
EVALUATED_AT = datetime(2026, 11, 26, 3, 0, tzinfo=timezone.utc)
TRACE_ID = "t-001"


# --- QC ごとの値（compute_total_score などの入力）-----------------------------


def scores(changes: Mapping[str, float] | None = None) -> dict[str, float]:
    """書いていない QC はすべて 4.0。"""
    return {qc: 4.0 for qc in QC_IDS} | dict(changes or {})


def eligible(ineligible: tuple[str, ...] = ()) -> dict[str, bool]:
    """全 QC 算出対象。渡した QC だけ算出対象外にする。"""
    return {qc: qc not in ineligible for qc in QC_IDS}


def weights(changes: Mapping[str, float] | None = None) -> dict[str, float]:
    """全 QC 重み 1.0。渡した QC だけ変える。"""
    return {qc: 1.0 for qc in QC_IDS} | dict(changes or {})


# --- YAML の中身（cli が読み込んだ後の dict）-----------------------------------


def yaml_s() -> dict[str, Any]:
    """YAML-S（三値）。呼ぶたびに新しい dict を返すので、ケースの中で書き換えてよい。"""
    return {
        "config_version": "v1",
        "judge_output_format": "ternary",
        "normalization": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
        "defaults": {
            "eligible": {qc: True for qc in QC_IDS},
            "weights": {qc: 1.0 for qc in QC_IDS},
        },
        "products": {
            "product_a": {"eligible": {"QC-04": False}, "weights": {"QC-03": 2.0}},
        },
    }


def yaml_s5() -> dict[str, Any]:
    """YAML-S5（五段階）。マッピングのキーは YAML の整数。"""
    raw = yaml_s()
    raw["judge_output_format"] = "five_level"
    raw["normalization"] = {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}
    return raw


def yaml_d() -> dict[str, Any]:
    """YAML-D（異常検知 Config）。"""
    return {
        "floor": 3.2,
        "gradual_threshold": -0.3,
        "sudden_threshold": -0.3,
        "hard_gate_rate_threshold": 0.03,
        "degrade_threshold": -0.3,
        "window_days": 7,
        "benchmark_report_days": 90,
        "pool_retention_days": 90,
        "retention_years": 1,
        "timezone": "Asia/Tokyo",
    }


# --- Config ------------------------------------------------------------------


def product_config(
    product_id: str = "product_b",
    *,
    config_version: str = "v1",
    judge_output_format: str = "ternary",
    normalization: Mapping[str, float] = TERNARY,
    qc_ids: tuple[str, ...] = QC_IDS,
    eligible: Mapping[str, bool] | None = None,
    weights: Mapping[str, float] | None = None,
) -> ProductScoringConfig:
    """全 QC 算出対象・重み 1.0 を基本に、渡した所だけ変えた ProductScoringConfig。"""
    return ProductScoringConfig(
        product_id=product_id,
        config_version=config_version,
        judge_output_format=judge_output_format,
        normalization=dict(normalization),
        qc_ids=qc_ids,
        eligible={qc: True for qc in qc_ids} | dict(eligible or {}),
        weights={qc: 1.0 for qc in qc_ids} | dict(weights or {}),
    )


def scoring_config_s(product_overrides: Mapping[str, QcOverride] | None = None) -> ScoringConfig:
    """ScoringConfig-S（YAML-S を検証した結果と同じ値。CF-01）。

    product_overrides を渡すと上書きだけ差し替える（RP-07 の Product_A）。
    """
    if product_overrides is None:
        product_overrides = {"product_a": QcOverride(eligible={"QC-04": False}, weights={"QC-03": 2.0})}
    return ScoringConfig(
        config_version="v1",
        judge_output_format="ternary",
        normalization=dict(TERNARY),
        qc_ids=QC_IDS,
        default_eligible={qc: True for qc in QC_IDS},
        default_weights={qc: 1.0 for qc in QC_IDS},
        product_overrides=product_overrides,
    )


# Config-A/B/B5（3章「共通の前提」。YAML-S・YAML-S5 を検証・合成した結果と同じ値: CF-02・CF-03）
CONFIG_B = product_config()
CONFIG_A = product_config("product_a", eligible={"QC-04": False}, weights={"QC-03": 2.0})
CONFIG_B5 = product_config(judge_output_format="five_level", normalization=FIVE_LEVEL)

# 以下はテスト要件が「直接作る」と決めているもの。
CONFIG_T = product_config()  # unit_test_scoring.md の Config T（三値）
CONFIG_F = product_config(judge_output_format="five_level", normalization=FIVE_LEVEL)  # Config F（五段階）
CONFIG_K = product_config(qc_ids=("QC-10", "QC-2"))
CONFIG_N = product_config("product_c", eligible={qc: False for qc in QC_IDS})


# --- 生評価 ------------------------------------------------------------------


def raw(
    labels: Mapping[str, Any],
    *,
    output_format: str = "ternary",
    product_id: str = "product_b",
) -> RawJudgeResult:
    return RawJudgeResult(
        trace_id=TRACE_ID,
        product_id=product_id,
        output_format=output_format,
        qc_results={qc: QcJudgement(label=label) for qc, label in labels.items()},
        evaluated_at_utc=EVALUATED_AT,
    )


def labels_b(changes: Mapping[str, Any] | None = None, *, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    """Raw-B のラベル（QC-01〜QC-05 すべて "OK"）から、渡した所だけ変える。"""
    labels: dict[str, Any] = {qc: "OK" for qc in QC_IDS} | dict(changes or {})
    for qc in drop:
        del labels[qc]
    return labels


def labels_b5(changes: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """五段階のラベル（すべて整数 5）から、渡した所だけ変える。"""
    return {qc: 5 for qc in QC_IDS} | dict(changes or {})


# --- ScoringError（文言は設計 3-15）-------------------------------------------


def scoring_error(kind: ScoringErrorKind, qc_id: str | None, detail: str) -> ScoringError:
    return ScoringError(kind=kind, trace_id=TRACE_ID, qc_id=qc_id, detail=detail)


def format_mismatch(raw_format: str, config_format: str) -> ScoringError:
    return scoring_error(
        ScoringErrorKind.FORMAT_MISMATCH,
        None,
        f"出力形式が Config と一致しません（生評価: {raw_format}, Config: {config_format}）",
    )


def unknown_qc(qc_id: str) -> ScoringError:
    return scoring_error(ScoringErrorKind.UNKNOWN_QC, qc_id, f"{qc_id} は Config に定義がありません")


def unknown_label(qc_id: str, label: str, config_format: str) -> ScoringError:
    return scoring_error(
        ScoringErrorKind.UNKNOWN_LABEL,
        qc_id,
        f"{qc_id} のラベル「{label}」は正規化マッピングにありません（形式: {config_format}）",
    )


def missing_qc(qc_id: str) -> ScoringError:
    return scoring_error(
        ScoringErrorKind.MISSING_QC,
        qc_id,
        f"{qc_id} は算出対象ですが、生評価にありません（Judge の出力が欠けていないか、"
        "プロダクトの上書きで算出対象外にし忘れていないかを確認してください）",
    )


# --- 日次集計（unit_test_aggregation_detection.md の ev・evs・fb・day）--------------


BASE_DATE = date(2026, 11, 26)
_serial = itertools.count(1)


def d(month: int, day: int) -> date:
    return date(2026, month, day)


def fb(key: str, day: date, rating: str, comment: str | None = None, *, message_id: str = "m-1") -> FeedbackRecord:
    """人間評価1件（idempotency_key = key、日付 = day）。"""
    return FeedbackRecord(
        idempotency_key=key,
        product_id="p1",
        message_id=message_id,
        rating=rating,
        timestamp_utc=datetime(day.year, day.month, day.day, 3, tzinfo=timezone.utc),
        target_date_jst=day,
        comment=comment,
    )


def ev(
    day: date,
    score: float,
    *,
    hard_gate: bool = False,
    qc: Mapping[str, float | None] | None = None,
    eligible: Mapping[str, bool] | None = None,
    feedbacks: Sequence[FeedbackRecord] = (),
    config_version: str = "v1",
    product_id: str = "p1",
    message_id: str | None = None,
) -> EvaluationWithFeedback:
    """p1 の評価1件。qc を省くと全 QC 4.0・算出対象。"""
    n = next(_serial)
    qc_scores = dict(qc) if qc is not None else {q: 4.0 for q in QC_IDS}
    qc_eligible = {q: True for q in qc_scores} | dict(eligible or {})
    record = EvaluationRecord(
        trace_id=f"t-{n:04d}",
        message_id=message_id if message_id is not None else f"m-{n:04d}",
        product_id=product_id,
        idempotency_key=f"judge#t-{n:04d}",
        evaluated_at_utc=datetime(day.year, day.month, day.day, 3, tzinfo=timezone.utc),
        target_date_jst=day,
        adjusted_score=score,
        flat_score=score,
        hard_gate_triggered=hard_gate,
        adjusted_score_unclamped=None if hard_gate else score,
        flat_score_unclamped=None if hard_gate else score,
        qc_raw_labels={},
        qc_scores=qc_scores,
        qc_reasons={},
        qc_eligible=qc_eligible,
        config_version=config_version,
    )
    return EvaluationWithFeedback(evaluation=record, feedbacks=tuple(feedbacks))


def evs(day: date, scores_: Sequence[float]) -> list[EvaluationWithFeedback]:
    """day に、調整後スコアが scores_ の評価を1件ずつ作る。"""
    return [ev(day, s) for s in scores_]


def day_stats(
    day: date,
    count: int = 0,
    total: float = 0.0,
    hard_gate: int = 0,
    *,
    feedback_count: int = 0,
    thumbs_down_count: int = 0,
    qc_score_sum: Mapping[str, float] | None = None,
    qc_count: Mapping[str, int] | None = None,
    config_versions: tuple[str, ...] = (),
) -> DayStats:
    return DayStats(
        date=day,
        eval_count=count,
        score_sum=total,
        hard_gate_count=hard_gate,
        qc_score_sum=dict(qc_score_sum or {}),
        qc_count=dict(qc_count or {}),
        feedback_count=feedback_count,
        thumbs_down_count=thumbs_down_count,
        config_versions=config_versions,
    )


def day(target: date, count: int, total: float) -> DayStats:
    """unit_test_aggregation_detection.md の day(日付, 件数, 合計)。window_stats 用（他の項目は0か空）。"""
    return day_stats(target, count, total)


def agg(
    *,
    a: tuple[int, float, int] = (0, 0.0, 0),
    b: tuple[int, float] = (0, 0.0),
    c: tuple[int, float] = (0, 0.0),
    d_: tuple[int, float] = (0, 0.0),
    product_id: str = "p1",
    base_date: date = BASE_DATE,
) -> DailyAggregate:
    """検知のケース用に DailyAggregate を直接作る（window_days = 7 の窓）。"""

    def window(start_back: int, end_back: int, value: tuple[int, float]) -> WindowStats:
        return WindowStats(
            start=base_date - timedelta(days=start_back),
            end=base_date - timedelta(days=end_back),
            eval_count=value[0],
            score_sum=value[1],
        )

    return DailyAggregate(
        product_id=product_id,
        base_date=base_date,
        a=day_stats(base_date, *a),
        b=window(6, 0, b),
        c=window(7, 1, c),
        d=window(13, 7, d_),
        days=(),
    )


# --- ベンチマーク（unit_test_benchmark_report.md 5-4 の R(...)）-------------------

EXEC_0000 = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
EXEC_0100 = datetime(2026, 11, 27, 1, 0, tzinfo=timezone.utc)


# R の diff（unit_test_benchmark_report.md 5-4 の表）。新 − 基準 を10進で引いた値を値で書く。
# diff_for_compare を通さないので、丸めが未実装でも summarize_runs・build_daily_report まで届く。
# 表に無い組は KeyError にして、要件の表と一緒に足すようにする。
RUN_DIFFS: dict[tuple[float, float], float] = {
    (3.5, 3.5): 0.0, (3.5, 3.6): 0.1, (3.5, 3.4): -0.1, (3.5, 3.3): -0.2, (3.5, 3.2): -0.3, (3.5, 3.1): -0.4,
    (3.5, 3.11): -0.39, (3.5, 3.12): -0.38, (3.5, 3.205): -0.295, (3.5, 3.21): -0.29, (3.5, 3.2125): -0.2875,
    (3.5, 3.0): -0.5, (4.0, 4.0): 0.0, (3.0, 2.8): -0.2, (3.8, 3.5): -0.3, (4.0, 3.6): -0.4, (3.5, 2.9): -0.6,
    (3.5, 2.5): -1.0,
}


def run_result(
    base: float,
    new: float,
    *,
    run_id: str = "run-1",
    executed_at: datetime = EXEC_0000,
    kind: BenchmarkKind = BenchmarkKind.CONFIG_CHANGE,
    base_version: str = "v1",
    new_version: str = "v2",
    product_id: str = "product_a",
    flat_diff: float | None = None,
    new_judge_model_id: str | None = None,
    new_judge_prompt_version: str | None = None,
) -> BenchmarkRunResult:
    """回帰結果1件（設計 3-9 の形）。diff は RUN_DIFFS の値、flat_diff は書かなければ diff と同じ。"""
    diff = RUN_DIFFS[(base, new)]
    return BenchmarkRunResult(
        run_id=run_id,
        trace_id=f"t-{next(_serial):04d}",
        product_id=product_id,
        kind=kind,
        executed_at_utc=executed_at,
        base_adjusted_score=base,
        new_adjusted_score=new,
        base_flat_score=base,
        new_flat_score=new,
        diff=diff,
        flat_diff=diff if flat_diff is None else flat_diff,
        base_config_version=base_version,
        new_config_version=new_version,
        new_judge_model_id=new_judge_model_id,
        new_judge_prompt_version=new_judge_prompt_version,
    )
