"""日次集計・劣化検知・レポートの main（usecases.daily.run_daily）の単体テスト（3-13-4・D-96）。"""

from __future__ import annotations

import unittest
from datetime import date, datetime, time, timedelta, timezone
from typing import Sequence

from genai_quality_monitor.adapters.mock import (
    SQLiteBenchmarkRepository,
    SQLiteEvaluationRepository,
    SQLiteFeedbackRepository,
    connect,
)
from genai_quality_monitor.core.models import (
    Alert,
    AlertKind,
    BenchmarkKind,
    BenchmarkRunResult,
    DetectionConfig,
    Report,
)
from genai_quality_monitor.core.timeutil import JST
from genai_quality_monitor.usecases.daily import run_daily
from tests.factories import evaluation

BASE_DATE = date(2026, 11, 23)
DET = DetectionConfig()


def _run(trace_id: str, product_id: str, day: date) -> BenchmarkRunResult:
    return BenchmarkRunResult(
        run_id=f"run-{trace_id}", trace_id=trace_id, product_id=product_id,
        kind=BenchmarkKind.JUDGE_CHANGE,
        executed_at_utc=datetime.combine(day, time(12), tzinfo=JST).astimezone(timezone.utc),
        base_adjusted_score=3.5, new_adjusted_score=3.4, base_flat_score=3.6, new_flat_score=3.5,
        diff=-0.1, flat_diff=-0.1, base_config_version="v1", new_config_version="v1",
    )


class _Writer:
    def __init__(self, log: list, fail_for: str | None = None) -> None:
        self.log, self.fail_for = log, fail_for
        self.reports: dict[str, Report] = {}

    def write(self, report: Report) -> Sequence[str]:
        if report.product_id == self.fail_for:
            raise RuntimeError(f"書き出しに失敗: {report.product_id}")
        self.log.append(("write", report.product_id))
        self.reports[report.product_id] = report
        return [f"{report.product_id}.md"]


class _Notifier:
    def __init__(self, log: list) -> None:
        self.log = log

    def notify(self, alerts: Sequence[Alert]) -> None:
        self.log.append(("notify", tuple(a.kind for a in alerts)))


class _SpyPool:
    """回帰結果の読み方（F6）を記録する。"""

    def __init__(self, inner: SQLiteBenchmarkRepository) -> None:
        self.inner, self.calls = inner, []

    def list_run_results_between(self, first: date, last: date, product_id: str):
        self.calls.append((first, last, product_id))
        return self.inner.list_run_results_between(first, last, product_id)


class RunDailyTest(unittest.TestCase):
    def setUp(self) -> None:
        conn = connect()
        self.addCleanup(conn.close)
        evals = SQLiteEvaluationRepository(conn)
        self.feedbacks = SQLiteFeedbackRepository(conn)
        bench = SQLiteBenchmarkRepository(conn)
        at = datetime.combine(BASE_DATE, time(12), tzinfo=JST).astimezone(timezone.utc)
        # product-a: 基準日の1件が即0点 → ① 最低許容ライン割れと ④ 即0点の急増が発火する。product-b: 発火しない
        evals.save(evaluation("product-a_t1", message_id="m-a", target_date_jst=BASE_DATE, evaluated_at_utc=at,
                              adjusted_score=0.0, flat_score=0.0, hard_gate_triggered=True,
                              adjusted_score_unclamped=None, flat_score_unclamped=None))
        evals.save(evaluation("product-b_t1", product_id="product-b", message_id="m-b",
                              target_date_jst=BASE_DATE, evaluated_at_utc=at))
        # 回帰結果: 期間の最初の日・期間の外（91日前）・別プロダクト
        first = BASE_DATE - timedelta(days=DET.benchmark_report_days - 1)
        for r in (_run("in", "product-a", first), _run("old", "product-a", first - timedelta(days=1)),
                  _run("b", "product-b", BASE_DATE)):
            bench.save_run_result(r)
        self.pool = _SpyPool(bench)
        self.log: list = []

    def _daily(self, writer: _Writer):
        return run_daily(self.feedbacks, self.pool, _Notifier(self.log), writer, detection=DET, base_date=BASE_DATE)

    def test_writes_then_notifies_per_product(self) -> None:
        s = self._daily(_Writer(self.log))
        self.assertEqual(s.failed, {})
        self.assertEqual(s.products, ("product-a", "product-b"))
        # D-35: 書き出しの後に通知。アラートの無いプロダクトは通知しない
        fired = (AlertKind.BELOW_FLOOR, AlertKind.HARD_GATE_SPIKE)
        self.assertEqual(self.log, [("write", "product-a"), ("notify", fired), ("write", "product-b")])
        self.assertEqual(tuple(a.kind for a in s.alerts["product-a"]), fired)
        self.assertEqual(s.alerts["product-b"], ())
        self.assertEqual(s.report_paths, ["product-a.md", "product-b.md"])

    def test_reads_benchmark_runs_for_report_window_and_product(self) -> None:
        # F6: 直近 benchmark_report_days 日・そのプロダクトの分だけを読む。期間外の回帰結果があっても
        # build_daily_report の OUT_OF_WINDOW で止まらない
        writer = _Writer(self.log)
        s = self._daily(writer)
        first = BASE_DATE - timedelta(days=DET.benchmark_report_days - 1)
        self.assertEqual(self.pool.calls, [(first, BASE_DATE, "product-a"), (first, BASE_DATE, "product-b")])
        self.assertEqual(s.failed, {})

        # 読んだ回帰結果がレポートの回帰欄まで届く（期間外の run-old・別プロダクトの分は載らない）
        def run_ids(product_id: str) -> tuple[str, ...]:
            t = next(t for t in writer.reports[product_id].tables if t.name == "benchmark_runs")
            return tuple(r["run_id"] for r in t.rows)

        self.assertEqual(run_ids("product-a"), ("run-in",))
        self.assertEqual(run_ids("product-b"), ("run-b",))

    def test_failure_in_one_product_continues_with_next(self) -> None:
        # D-14・D-96: 失敗したプロダクトは (例外の型名, 文言) を残し、次のプロダクトへ進む。
        # 書き出しに失敗したプロダクトは通知しない（D-35）
        s = self._daily(_Writer(self.log, fail_for="product-a"))
        self.assertEqual(s.failed, {"product-a": ("RuntimeError", "書き出しに失敗: product-a")})
        self.assertEqual(self.log, [("write", "product-b")])
        self.assertEqual(s.report_paths, ["product-b.md"])

    def test_no_records_means_no_products(self) -> None:
        conn = connect()
        self.addCleanup(conn.close)
        s = run_daily(SQLiteFeedbackRepository(conn), self.pool, _Notifier(self.log), _Writer(self.log),
                      detection=DET, base_date=BASE_DATE)
        self.assertEqual((s.products, s.failed, s.report_paths, self.log), ((), {}, [], []))


if __name__ == "__main__":
    unittest.main()
