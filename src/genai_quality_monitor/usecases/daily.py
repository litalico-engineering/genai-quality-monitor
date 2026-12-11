"""日次集計・劣化検知・レポートの main（設計 3-13-4・D-96）。

基準日を含む直近 14 日（2 × window_days）の評価と人間評価を読み、その中に出てくるプロダクトごとに
集計 → 検知 → レポートの書き出し → 通知 の順で進める（D-35）。1つのプロダクトで例外が出ても、
種類と文言を failed に残して次のプロダクトへ進む（D-14）。failed があれば cli は失敗の終了コードで終える。

AlertRepository（F9）がまだ無いので、アラートは保存せず、レポートのアラート履歴は
この実行で出たそのプロダクトのアラートだけにする（D-96 の暫定）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from ..core.aggregation import aggregate_daily, discover_products
from ..core.calibration import build_thumbs_down_rows
from ..core.detection import detect
from ..core.models import Alert, DailyReportInput, DetectionConfig
from ..core.report import build_daily_report
from ..ports.benchmark_repository import BenchmarkRepository
from ..ports.feedback_repository import FeedbackRepository
from ..ports.notifier import Notifier
from ..ports.report_writer import ReportWriter


@dataclass
class DailySummary:
    products: tuple[str, ...] = ()
    alerts: dict[str, tuple[Alert, ...]] = field(default_factory=dict)  # product_id → 発火したアラート
    report_paths: list[str] = field(default_factory=list)
    failed: dict[str, tuple[str, str]] = field(default_factory=dict)  # product_id → (例外の型名, 文言)（D-96）


def run_daily(
    feedbacks: FeedbackRepository,
    pool: BenchmarkRepository,
    notifier: Notifier,
    writer: ReportWriter,
    *,
    detection: DetectionConfig,
    base_date: date,
) -> DailySummary:
    start = base_date - timedelta(days=2 * detection.window_days - 1)  # 14 日分（F5）
    runs_from = base_date - timedelta(days=detection.benchmark_report_days - 1)  # 回帰は直近 90 日（D-11）
    records = feedbacks.list_evaluations_with_feedback(start, base_date)
    summary = DailySummary(products=discover_products(records))
    for product_id in summary.products:
        try:
            mine = [r for r in records if r.evaluation.product_id == product_id]
            agg = aggregate_daily(mine, product_id, base_date, detection.window_days)
            result = detect(agg, detection)
            summary.alerts[product_id] = result.alerts
            # F9 までは保存せず、履歴は今回のアラートだけ（D-96）
            history = result.alerts
            runs = pool.list_run_results_between(runs_from, base_date, product_id)  # F6
            report = build_daily_report(DailyReportInput(
                product_id=product_id, base_date=base_date, aggregate=agg, detection=result,
                alert_history=tuple(history), benchmark_results=tuple(runs),
                thumbs_down_rows=build_thumbs_down_rows(mine, start, base_date),
                detection_config=detection,
            ))
            summary.report_paths.extend(writer.write(report))  # 先に書き出す（D-35）
            if result.alerts:
                notifier.notify(result.alerts)  # 書き出しの後。再実行で二重に届かない
        except Exception as e:  # 他のプロダクトは続ける（D-14）
            summary.failed[product_id] = (type(e).__name__, str(e))
    return summary
