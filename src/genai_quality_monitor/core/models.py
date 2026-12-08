"""Core と Port の間で受け渡すデータ型。I/O 手段には依存しない。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping


class EventType(StrEnum):
    LLM_INVOCATION = "llm_invocation"
    FEEDBACK = "feedback"
    JUDGE_RESULT = "judge_result"  # モック用の暫定イベント（正本スキーマには未定義）


@dataclass(frozen=True)
class RawEvent:
    """取り込み前の生イベント。payload は正本スキーマ準拠の JSON オブジェクト。"""

    event_type: str
    payload: Mapping[str, Any]
    idempotency_key: str
    source: str  # 読み込み元（ファイル名:行番号 など）。ログ・調査用


@dataclass(frozen=True)
class RejectedEvent:
    """読み込めなかったイベント（本番では DLQ に退避されるもの）。"""

    source: str
    reason: str
    raw: str


@dataclass(frozen=True)
class EvaluationRecord:
    """集計用DB（長期保存）に保存する一件ごとの評価結果。"""

    trace_id: str
    message_id: str | None
    product_id: str
    idempotency_key: str
    evaluated_at_utc: datetime
    target_date_jst: date
    adjusted_score: float
    flat_score: float
    hard_gate_triggered: bool
    # 0.0 の下限で止める前の値（ScoreResult から写す。負もある）。即0点なら None。
    # 渡し忘れに気づけるよう既定値は付けない。
    adjusted_score_unclamped: float | None
    flat_score_unclamped: float | None
    qc_raw_labels: Mapping[str, Any]
    qc_scores: Mapping[str, float]
    qc_reasons: Mapping[str, str | None]
    qc_eligible: Mapping[str, bool]
    config_version: str
    judge_model_id: str | None = None
    judge_prompt_version: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None


@dataclass(frozen=True)
class FeedbackRecord:
    """人間評価フィードバック。スコアには混ぜず独立して保持する。"""

    idempotency_key: str
    product_id: str
    message_id: str
    rating: str  # "thumbs_up" | "thumbs_down"
    timestamp_utc: datetime
    target_date_jst: date
    trace_id: str | None = None
    comment: str | None = None
    category: str | None = None


@dataclass(frozen=True)
class EvaluationWithFeedback:
    """評価と、product_id + message_id で結合した人間評価。"""

    evaluation: EvaluationRecord
    feedbacks: tuple[FeedbackRecord, ...]


@dataclass(frozen=True)
class ContentRecord:
    """仮名化済みの入出力テキスト。既存基盤が保存したもの（本システムは読むだけ）。"""

    trace_id: str
    product_id: str
    timestamp_utc: datetime
    target_date_jst: date
    message_id: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None
    input_text: str | None = None
    output_text: str | None = None
    is_truncated: bool = False


@dataclass(frozen=True)
class BenchmarkPoolEntry:
    """ベンチマーク用DB（直近プール）の一件。基準スコアのみ持ち、本文は ContentStore から読む。"""

    trace_id: str
    product_id: str
    target_date_jst: date
    stored_at_utc: datetime
    base_adjusted_score: float
    base_flat_score: float
    base_qc_scores: Mapping[str, float]
    config_version: str
    message_id: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None


class BenchmarkKind(StrEnum):
    CONFIG_CHANGE = "config_change"
    JUDGE_CHANGE = "judge_change"


@dataclass(frozen=True)
class BenchmarkRunResult:
    """ベースライン突合の結果（テストセット1件の基準スコア vs 新スコア。設計 3-9）。

    diff は調整後スコアの差（デグレ判定に使う）、flat_diff はフラットスコアの差（記録だけ: D-30）。
    どちらも diff_for_compare(新, 基準) で取った値を持つ（float で引かない: D-32）。
    Judge の版は judge_change のときだけ入る。
    """

    run_id: str
    trace_id: str
    product_id: str
    kind: BenchmarkKind
    executed_at_utc: datetime
    base_adjusted_score: float
    new_adjusted_score: float
    base_flat_score: float
    new_flat_score: float
    diff: float
    flat_diff: float
    base_config_version: str
    new_config_version: str
    new_judge_model_id: str | None = None
    new_judge_prompt_version: str | None = None


@dataclass(frozen=True)
class JudgeRequest:
    """Judge に評価させる対象。"""

    trace_id: str
    product_id: str
    input_text: str | None
    output_text: str | None
    message_id: str | None = None


@dataclass(frozen=True)
class QcJudgement:
    label: Any  # "OK"/"warning"/"critical" または 1〜5
    reason: str | None = None


@dataclass(frozen=True)
class RawJudgeResult:
    """Judge の生評価（正規化前）。"""

    trace_id: str
    product_id: str
    output_format: str  # "ternary" | "five_level"
    qc_results: Mapping[str, QcJudgement]
    evaluated_at_utc: datetime
    message_id: str | None = None
    judge_model_id: str | None = None
    judge_prompt_version: str | None = None


class AlertKind(StrEnum):
    BELOW_FLOOR = "below_floor"  # ① 最低許容ライン割れ
    GRADUAL_DECLINE = "gradual_decline"  # ② 漸減
    SUDDEN_DROP = "sudden_drop"  # ③ 急落
    HARD_GATE_SPIKE = "hard_gate_spike"  # ④ 突発事故


@dataclass(frozen=True)
class Alert:
    kind: AlertKind
    target_date: date
    value: float
    threshold: float
    product_id: str | None = None
    message: str = ""


@dataclass(frozen=True)
class ReportTable:
    name: str  # CSV ファイル名にも使う（英数字・アンダースコア）
    title: str
    columns: tuple[str, ...]
    rows: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class Report:
    title: str
    target_date: date
    summary: tuple[str, ...] = ()
    alerts: tuple[Alert, ...] = ()
    tables: tuple[ReportTable, ...] = field(default_factory=tuple)
    product_id: str | None = None


# --- Config（設計 3-3・3-4）---------------------------------------------------


@dataclass(frozen=True)
class QcOverride:
    """プロダクトごとの上書き。どちらも一部の QC だけでよい。"""

    eligible: Mapping[str, bool] = field(default_factory=dict)
    weights: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoringConfig:
    """変換ステップ Config ファイル1つ分（検証済み）。"""

    config_version: str
    judge_output_format: str  # ternary / five_level
    normalization: Mapping[str, float]  # ラベル（文字列）→ 0.0〜4.0
    qc_ids: tuple[str, ...]
    default_eligible: Mapping[str, bool]
    default_weights: Mapping[str, float]
    product_overrides: Mapping[str, QcOverride] = field(default_factory=dict)


@dataclass(frozen=True)
class ProductScoringConfig:
    """既定値に上書きを重ねた、1プロダクト用の Config。eligible・weights は全 QC 分そろっている。

    作った後は書き換えられない。normalization・eligible・weights は渡された Mapping を写した
    読み取り専用の Mapping にするので、書き換えようとすると TypeError になり、
    渡した元の dict を後で変えても影響しない。
    """

    product_id: str
    config_version: str
    judge_output_format: str
    normalization: Mapping[str, float]
    qc_ids: tuple[str, ...]
    eligible: Mapping[str, bool]
    weights: Mapping[str, float]

    def __post_init__(self) -> None:
        for name in ("normalization", "eligible", "weights"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


# --- スコア化の結果（設計 3-3・3-6）-------------------------------------------


@dataclass(frozen=True)
class ScoreResult:
    """総合品質スコア化の結果。即0点なら *_unclamped は None。"""

    adjusted_score: float
    flat_score: float
    hard_gate_triggered: bool
    adjusted_score_unclamped: float | None
    flat_score_unclamped: float | None


@dataclass(frozen=True)
class ScoredJudgement:
    """1件スコア化の成功。qc_scores・qc_eligible は Config の全 QC 分（qc_scores は None を含みうる）。

    作った後は書き換えられない。qc_scores・qc_eligible は渡された Mapping を写した読み取り専用の
    Mapping にするので、書き換えようとすると TypeError になり、渡した元の dict を後で変えても影響しない（D-63）。
    """

    trace_id: str
    product_id: str
    config_version: str
    result: ScoreResult
    qc_scores: Mapping[str, float | None]
    qc_eligible: Mapping[str, bool]

    def __post_init__(self) -> None:
        for name in ("qc_scores", "qc_eligible"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


@dataclass(frozen=True)
class DetectionConfig:
    """異常検知 Config ファイル1つ分（検証済み）。既定値は設計 3-3 の値。"""

    floor: float = 3.2
    gradual_threshold: float = -0.3
    sudden_threshold: float = -0.3
    hard_gate_rate_threshold: float = 0.03
    degrade_threshold: float = -0.3
    window_days: int = 7
    benchmark_report_days: int = 90
    pool_retention_days: int = 90
    retention_years: int = 1
    timezone: str = "Asia/Tokyo"


# --- 日次集計（設計 3-3・3-7）---------------------------------------------------


def _ratio(numerator: int, denominator: int) -> float | None:
    """件数を件数で割る（率）。件数0なら None（P7）。"""
    return numerator / denominator if denominator else None


def _mean(total: float, count: int) -> float | None:
    """合計を件数で割る（平均）。Decimal のまま割ってから float に戻す（D-54）。件数0なら None（P7）。"""
    return float(Decimal(str(total)) / count) if count else None


@dataclass(frozen=True)
class DayStats:
    """1日分の集計。人間評価は人間評価の日付で数える。

    作った後は書き換えられない。qc_score_sum・qc_count は渡された Mapping を写した読み取り専用の
    Mapping にするので、書き換えようとすると TypeError になり、渡した元の dict を後で変えても影響しない（D-65）。
    """

    date: date
    eval_count: int
    score_sum: float
    hard_gate_count: int
    qc_score_sum: Mapping[str, float]
    qc_count: Mapping[str, int]
    feedback_count: int
    thumbs_down_count: int
    config_versions: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("qc_score_sum", "qc_count"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))

    @property
    def daily_score(self) -> float | None:
        """日次スコア（調整後スコアの平均）。"""
        return _mean(self.score_sum, self.eval_count)

    @property
    def hard_gate_rate(self) -> float | None:
        """即0点率。"""
        return _ratio(self.hard_gate_count, self.eval_count)

    @property
    def human_bad_rate(self) -> float | None:
        """thumbs_down ÷（thumbs_up + thumbs_down）。人間評価が無ければ None（D-8）。"""
        return _ratio(self.thumbs_down_count, self.feedback_count)

    def qc_average(self, qc_id: str) -> float | None:
        """その QC の平均（算出対象でスコアのある評価だけ）。"""
        return _mean(self.qc_score_sum.get(qc_id, 0.0), self.qc_count.get(qc_id, 0))


@dataclass(frozen=True)
class WindowStats:
    """期間（両端を含む）の集計。"""

    start: date
    end: date
    eval_count: int
    score_sum: float

    @property
    def average(self) -> float | None:
        """移動平均。合計 ÷ 件数（日ごとの平均の平均ではない）。"""
        return _mean(self.score_sum, self.eval_count)


@dataclass(frozen=True)
class DailyAggregate:
    """日次単位集計の結果。days は直近 2×window 日・日付の古い順。"""

    product_id: str
    base_date: date
    a: DayStats
    b: WindowStats
    c: WindowStats
    d: WindowStats
    days: tuple[DayStats, ...]


# --- 劣化検知（設計 3-3・3-8）---------------------------------------------------


class CriterionStatus(StrEnum):
    FIRED = "fired"
    NOT_FIRED = "not_fired"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class CriterionResult:
    """基準1つ分。value・threshold は丸める前の値（スキップなら value は None）。

    compared_value・compared_threshold は判定で実際に比べた値（小数第2位に丸めた Decimal。
    ④は百分率）。レポートはこの2つを出す（D-72）。スキップなら compared_value は None。
    """

    kind: AlertKind
    status: CriterionStatus
    value: float | None
    threshold: float
    compared_threshold: Decimal
    detail: str = ""
    compared_value: Decimal | None = None


@dataclass(frozen=True)
class DetectionResult:
    """劣化検知の結果。criteria は①〜④の順で必ず4つ、alerts は FIRED の分だけ。"""

    product_id: str
    base_date: date
    criteria: tuple[CriterionResult, ...]
    alerts: tuple[Alert, ...]


# --- ベンチマーク検証（設計 3-3・3-9）---------------------------------------------


@dataclass(frozen=True)
class RunContext:
    """回帰の実行1回分の情報（main が決める）。新スコアからは分からないものだけを持つ。

    新しい Config の版は ScoredJudgement.config_version から取るので、ここには持たない（D-69）。
    """

    run_id: str
    kind: BenchmarkKind
    executed_at_utc: datetime
    new_judge_model_id: str | None = None
    new_judge_prompt_version: str | None = None


@dataclass(frozen=True)
class BenchmarkSummary:
    """回帰の実行1回分（run_id × product_id）のまとめ。mean_flat_diff は判定に使わない（D-40）。

    平均は丸める前の Decimal で持ち、run_degraded もレポートも同じ値を同じ関数で丸める（D-72）。
    Judge の版は judge_change のときだけ入る（D-73）。
    """

    run_id: str
    product_id: str
    kind: BenchmarkKind
    executed_at_utc: datetime
    base_config_versions: tuple[str, ...]
    new_config_version: str
    new_judge_model_id: str | None
    new_judge_prompt_version: str | None
    count: int
    mean_diff: Decimal
    mean_flat_diff: Decimal
    degraded_count: int
    run_degraded: bool


@dataclass(frozen=True)
class ThumbsDownRow:
    """thumbs_down の付いた評価1件。shared_feedback_rows は同じ人間評価が付いた行数（D-37）。

    product_id は評価の product_id（レポート生成がほかの入力と同じプロダクトかを確かめる: D-74）。
    作った後は書き換えられない。qc_scores・qc_reasons は渡された Mapping を写した読み取り専用の
    Mapping にするので、書き換えようとすると TypeError になり、渡した元の dict を後で変えても影響しない（D-93）。
    """

    target_date: date
    product_id: str
    trace_id: str
    message_id: str | None
    adjusted_score: float
    adjusted_score_unclamped: float | None
    hard_gate_triggered: bool
    qc_scores: Mapping[str, float | None]
    qc_reasons: Mapping[str, str | None]
    comments: tuple[str, ...]
    shared_feedback_rows: int

    def __post_init__(self) -> None:
        for name in ("qc_scores", "qc_reasons"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


@dataclass(frozen=True)
class DailyReportInput:
    """レポート生成に渡すもの一式。"""

    product_id: str
    base_date: date
    aggregate: DailyAggregate
    detection: DetectionResult
    alert_history: tuple[Alert, ...]
    benchmark_results: tuple[BenchmarkRunResult, ...]
    thumbs_down_rows: tuple[ThumbsDownRow, ...]
    detection_config: DetectionConfig


@dataclass(frozen=True)
class PurgeCutoffs:
    """保持期間の削除の基準日。各リポジトリはこの日より前を消す。"""

    evaluations: date
    feedbacks: date
    alerts: date
    benchmark_pool: date
