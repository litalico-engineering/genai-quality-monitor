"""Core と Port の間で受け渡すデータ型。I/O 手段には依存しない。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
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
    qc_raw_labels: Mapping[str, Any]
    qc_scores: Mapping[str, float | None]  # 生評価に無い QC は None（Config の QC 名は残す）
    qc_reasons: Mapping[str, str | None]
    qc_eligible: Mapping[str, bool]
    config_version: str
    judge_model_id: str | None = None
    judge_prompt_version: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None
    # 減点合算の計算値そのもの（0.0 の下限で止める前。負の値もあり得る）。レポートで本来の値を見せるため。
    # 即0点（ハードゲート）のときは減点合算をしないので None
    adjusted_score_unclamped: float | None = None
    flat_score_unclamped: float | None = None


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
    base_qc_scores: Mapping[str, float | None]
    config_version: str
    message_id: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None


class BenchmarkKind(StrEnum):
    """ベンチマーク回帰で何を変えて比べたか。"""

    CONFIG_CHANGE = "config_change"  # 保存済みの Judge 生評価を新しい Config でスコア化し直す
    JUDGE_CHANGE = "judge_change"  # 本文を Judge に送り直し、新しい生評価でスコア化する


@dataclass(frozen=True)
class BenchmarkRunResult:
    """ベースライン突合の結果（基準スコア vs 新スコア）。"""

    run_id: str
    trace_id: str
    kind: BenchmarkKind
    base_adjusted_score: float
    new_adjusted_score: float
    executed_at_utc: datetime
    base_config_version: str
    new_config_version: str
    new_judge_model_id: str | None = None  # JUDGE_CHANGE のときだけ
    new_judge_prompt_version: str | None = None  # JUDGE_CHANGE のときだけ

    @property
    def diff(self) -> float:
        return self.new_adjusted_score - self.base_adjusted_score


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
