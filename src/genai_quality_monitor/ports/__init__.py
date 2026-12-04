"""Ports（Core が外部と通信するための窓口）。

各 Port の本番実装（差し替え先）:
- EventSource           : Ingest（既存基盤）が保存したイベントの読み出し
- IngestLedger          : DynamoDB Conditional Write（trace_id + timestamp で重複排除）
- EvaluationRepository  : DynamoDB（本システムの集計用テーブル・1年保持）
- FeedbackRepository    : DynamoDB（1年保持）
- BenchmarkRepository   : DynamoDB（基準スコアのプール・90日保持）
- ContentStore          : S3（既存基盤の仮名化済み入出力・90日TTL・読み取り専用）
- JudgeClient           : Judge LLM 呼び出し（Step Functions 経由）
- Notifier              : Slack
- ReportWriter          : Managed Grafana のデータソース
- AlertRepository       : DynamoDB（発火したアラートの履歴・1年保持）
"""

from .alert_repository import AlertRepository
from .benchmark_repository import BenchmarkRepository
from .content_store import ContentStore
from .evaluation_repository import EvaluationRepository
from .event_source import EventSource
from .feedback_repository import FeedbackRepository
from .ingest_ledger import IngestLedger
from .judge_client import JudgeClient, JudgeUnavailableError
from .notifier import Notifier
from .report_writer import ReportWriter

__all__ = [
    "AlertRepository",
    "BenchmarkRepository",
    "ContentStore",
    "EvaluationRepository",
    "EventSource",
    "FeedbackRepository",
    "IngestLedger",
    "JudgeClient",
    "JudgeUnavailableError",
    "Notifier",
    "ReportWriter",
]
