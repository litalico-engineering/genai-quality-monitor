"""通しテスト: 生 JSONL → 契約検証 → 取り込み → スコア算出 → 集計・検知 → ベンチマーク → 通知・レポート。

Core と mock の Adapters を、本番の main がつなぐはずの順に1本でつないで流す。契約検証〜スコア算出は
本番コード（stage_valid_lines・usecases.ingest）を、ベンチマーク回帰は usecases.benchmark を呼ぶ。
集計・検知以降のつなぎ方はまだ本番コードに無いので、テストの中（_Pipeline）に置く。各段の件数と、止まった段・飛ばした理由を PipelineResult に残す。

止まる箇所（docs/test/e2e_stop_points.md の SP-1〜SP-5）は expectedFailure で示す。直ったら
unexpected success で気づけるので、そのときに expectedFailure を外し、一覧も更新する（いまはすべて解決済み）。
"""

from __future__ import annotations

import io
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from genai_quality_monitor.adapters.contract_validator import ContractValidator, stage_valid_lines
from genai_quality_monitor.adapters.mock import (
    ConsoleNotifier,
    FixtureJudgeClient,
    LocalFileEventSource,
    MarkdownCsvReportWriter,
    SQLiteBenchmarkRepository,
    SQLiteContentStore,
    SQLiteEvaluationRepository,
    SQLiteFeedbackRepository,
    SQLiteIngestLedger,
    connect,
)
from genai_quality_monitor.cli import mock_smoke
from genai_quality_monitor.core.aggregation import aggregate_daily, discover_products
from genai_quality_monitor.core.calibration import build_thumbs_down_rows
from genai_quality_monitor.core.config_validation import validate_detection_config, validate_scoring_config
from genai_quality_monitor.core.detection import detect
from genai_quality_monitor.core.models import AlertKind, DailyReportInput, EventType
from genai_quality_monitor.core.report import build_daily_report
from genai_quality_monitor.usecases.benchmark import run_judge_change
from genai_quality_monitor.usecases.ingest import content_record_from_invocation, run_ingest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
SAMPLE_DIR = ROOT / "data" / "mock_input" / "sample"
SYNTHETIC_DIR = ROOT / "data" / "mock_input" / "synthetic"
BENCHMARK_FIXTURE = "benchmark_judge_results.jsonl"

BASE_DATE = date(2026, 11, 23)  # 基準日（JST の昨日）。sample の2件目がこの日
EXECUTED_AT = datetime(2026, 11, 23, 3, 0, tzinfo=timezone.utc)  # 回帰の実行日時（JST でも基準日）

SCORING_YAML = {
    "config_version": "e2e-v1",
    "judge_output_format": "ternary",
    "normalization": {"OK": 4.0, "warning": 2.0, "critical": 0.0},
    "defaults": {
        "eligible": {qc: True for qc in ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")},
        "weights": {qc: 1.0 for qc in ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")},
    },
    "products": {},
}
# 新しい Judge（fixture）は五段階なので、その出力形式に合う最新の Config（D-95）
SCORING_FIVE_YAML = {
    **SCORING_YAML,
    "config_version": "e2e-judge-v1",
    "judge_output_format": "five_level",
    "normalization": {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0},
}
DETECTION_YAML = {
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


@dataclass
class PipelineResult:
    """各段の結果。stopped_at が None なら、レポートまで届いた。"""

    contract_rejected: list[str] = field(default_factory=list)  # "ファイル:行 path メッセージ"
    source_rejected: int = 0
    ingested: dict[str, int] = field(default_factory=dict)
    duplicates: int = 0
    scored: int = 0
    scoring_errors: list[str] = field(default_factory=list)
    products: tuple[str, ...] = ()
    alert_kinds: dict[str, tuple[AlertKind, ...]] = field(default_factory=dict)
    benchmark_runs: int = 0
    benchmark_skipped: list[str] = field(default_factory=list)
    benchmark_scoring_errors: list[str] = field(default_factory=list)
    notified: str = ""
    report_paths: list[str] = field(default_factory=list)
    stopped_at: str | None = None


class _Pipeline:
    """本番の main がつなぐはずの順に、Core と mock の Adapters を呼ぶ。"""

    def __init__(self, input_dir: Path, work_dir: Path) -> None:
        self.input_dir = input_dir
        self.work_dir = work_dir
        self.scoring = validate_scoring_config(SCORING_YAML)
        self.new_scoring = validate_scoring_config(SCORING_FIVE_YAML)
        self.detection = validate_detection_config(DETECTION_YAML)
        self.conn = connect(work_dir / "e2e.sqlite3")
        self.ledger = SQLiteIngestLedger(self.conn)
        self.evaluations = SQLiteEvaluationRepository(self.conn)
        self.feedbacks = SQLiteFeedbackRepository(self.conn)
        self.benchmark = SQLiteBenchmarkRepository(self.conn)
        self.contents = SQLiteContentStore(self.conn)
        self.result = PipelineResult()

    def run(self, base_date: date) -> PipelineResult:
        try:
            self._ingest()
            if self.result.scored == 0:
                self.result.stopped_at = "score: 評価が1件もできない（judge_result が無いか、すべて算出エラー）"
                return self.result
            runs = self._benchmark(base_date)
            self._detect_and_report(base_date, runs)
            return self.result
        finally:
            self.conn.close()

    # 1. 契約検証（違反した行は取り込まない） → 2. 取り込み → 3. スコア算出（本番コードを呼ぶ）
    def _ingest(self) -> None:
        staged = self.work_dir / "staged"
        self.result.contract_rejected = stage_valid_lines(self.input_dir, staged, ContractValidator(SCHEMA_DIR))
        r = run_ingest(
            LocalFileEventSource(staged), self.ledger, self.feedbacks, self.evaluations, self.benchmark,
            self.scoring, on_invocation=lambda p: self.contents.seed(content_record_from_invocation(p)),
        )
        self.result.source_rejected = r.source_rejected
        self.result.ingested = r.ingested
        self.result.duplicates = r.duplicates
        self.result.scored = r.scored
        self.result.scoring_errors = r.scoring_errors

    # 4. ベンチマーク回帰（Judge の差し替え。本番コードを呼ぶ）。従来の Config と最新の Config を渡す（D-95）
    def _benchmark(self, base_date: date) -> list:
        fixture = self.input_dir / BENCHMARK_FIXTURE
        if not fixture.exists():
            self.result.benchmark_skipped.append(f"fixture なし: {fixture.name}")
            return []
        r = run_judge_change(
            self.benchmark, self.contents, FixtureJudgeClient.from_jsonl(fixture), self.scoring, self.new_scoring,
            run_id="e2e-run", executed_at_utc=EXECUTED_AT, detection=self.detection, base_date=base_date,
        )
        self.result.benchmark_skipped = r.skipped
        self.result.benchmark_scoring_errors = r.scoring_errors
        self.result.benchmark_runs = len(r.runs)
        return r.runs

    # 5. 集計 → 検知 → 通知 → 6. レポート（プロダクトごと）
    def _detect_and_report(self, base_date: date, runs: list) -> None:
        cfg = self.detection
        first_day = base_date - timedelta(days=2 * cfg.window_days - 1)
        all_records = self.feedbacks.list_evaluations_with_feedback(first_day, base_date)
        self.result.products = discover_products(all_records)
        alerts = []
        writer = MarkdownCsvReportWriter(self.work_dir / "report")
        for product_id in self.result.products:
            records = [r for r in all_records if r.evaluation.product_id == product_id]
            agg = aggregate_daily(records, product_id, base_date, cfg.window_days)
            detection = detect(agg, cfg)
            alerts.extend(detection.alerts)
            self.result.alert_kinds[product_id] = tuple(a.kind for a in detection.alerts)
            report = build_daily_report(DailyReportInput(
                product_id=product_id, base_date=base_date, aggregate=agg, detection=detection,
                alert_history=detection.alerts,
                benchmark_results=tuple(r for r in runs if r.product_id == product_id),
                thumbs_down_rows=build_thumbs_down_rows(records, first_day, base_date),
                detection_config=cfg,
            ))
            self.result.report_paths.extend(writer.write(report))
        buf = io.StringIO()
        ConsoleNotifier(stream=buf).notify(alerts)
        self.result.notified = buf.getvalue()


def _run(input_dir: Path, base_date: date = BASE_DATE) -> PipelineResult:
    with tempfile.TemporaryDirectory() as tmp:
        result = _Pipeline(input_dir, Path(tmp)).run(base_date)
        result.report_paths = [Path(p).name for p in result.report_paths]  # 一時フォルダは消えるので名前だけ残す
        return result


class EndToEndSampleTest(unittest.TestCase):
    """sample 入力で、最後のレポートまで1本で届くこと。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.r = _run(SAMPLE_DIR)

    def test_e2e01_reaches_report(self) -> None:
        self.assertIsNone(self.r.stopped_at)
        self.assertEqual(self.r.products, ("product-a",))
        self.assertTrue(any(name.endswith(".md") for name in self.r.report_paths), self.r.report_paths)

    def test_e2e02_every_stage_has_counts(self) -> None:
        self.assertEqual(self.r.contract_rejected, [])
        self.assertEqual(self.r.source_rejected, 0)
        self.assertEqual(self.r.ingested, {EventType.LLM_INVOCATION: 2, EventType.FEEDBACK: 1,
                                           EventType.JUDGE_RESULT: 2})
        self.assertEqual(self.r.scored, 2)
        self.assertEqual(self.r.scoring_errors, [])

    def test_e2e03_hard_gate_is_detected_and_notified(self) -> None:
        # 基準日の評価は1件で、QC-02 が critical（即0点）
        self.assertIn(AlertKind.HARD_GATE_SPIKE, self.r.alert_kinds["product-a"])
        self.assertTrue(self.r.notified.strip())

    def test_sp5_benchmark_runs_at_least_once(self) -> None:
        # SP-5（解決済み）: 新しい Judge（five_level）の生評価は、最新の Config で採点する（D-95）。
        # テストセットの2件とも回帰結果になり、算出エラー・スキップは無い
        self.assertEqual(self.r.benchmark_scoring_errors, [])
        self.assertEqual(self.r.benchmark_skipped, [])
        self.assertEqual(self.r.benchmark_runs, 2)

    def test_sp4_every_pool_entry_is_rejudged(self) -> None:
        # SP-4（解決済み）: テストセットの全件について、fixture に新しい Judge の生評価がある。
        # 生評価を採点できるか（算出エラー）は SP-5 で見る
        unavailable = [s for s in self.r.benchmark_skipped if s.startswith("Judge 不可")]
        self.assertEqual(unavailable, [])


class EndToEndSyntheticTest(unittest.TestCase):
    """synthetic 入力では、契約検証が働くことと、どこで止まるかを示す。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.r = _run(SYNTHETIC_DIR)

    def test_e2e05_contract_violations_are_dropped_before_ingest(self) -> None:
        rejected_lines = {x.split(" ")[0] for x in self.r.contract_rejected}
        # invalid.jsonl は全行が違反の例なので、全行が落ちる（行数は決め打ちしない）
        invalid_rows = sum(1 for line in (SYNTHETIC_DIR / "invalid.jsonl").read_text(encoding="utf-8").splitlines()
                           if line.strip())
        self.assertEqual(len([x for x in rejected_lines if x.startswith("invalid.jsonl:")]), invalid_rows)
        self.assertFalse(any(x.startswith("valid.jsonl:") for x in rejected_lines), rejected_lines)

    def test_e2e06_duplicates_are_ingested_once(self) -> None:
        self.assertGreater(self.r.duplicates, 0)

    def test_sp3_synthetic_reaches_report(self) -> None:
        # SP-3（解決済み）: synthetic にも judge_result と benchmark 用 fixture があり、レポートまで届く
        self.assertIsNone(self.r.stopped_at)
        self.assertEqual(self.r.scored, 2)
        self.assertEqual(self.r.products, ("product-a",))

    def test_sp5_synthetic_benchmark_runs(self) -> None:
        # SP-5（解決済み）: synthetic でも、テストセットの2件とも回帰結果になる
        self.assertEqual(self.r.benchmark_scoring_errors, [])
        self.assertEqual(self.r.benchmark_runs, 2)


class MockSmokeCliTest(unittest.TestCase):
    """CLI（mock_smoke）が、上の通しの流れと同じ契約検証・採点をしているか。"""

    def _run_cli(self, input_dir: Path) -> sqlite3.Connection:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        scoring_config = tmp / "scoring.yaml"
        scoring_config.write_text(yaml.safe_dump(SCORING_YAML), encoding="utf-8")
        new_scoring_config = tmp / "scoring_judge.yaml"
        new_scoring_config.write_text(yaml.safe_dump(SCORING_FIVE_YAML), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            mock_smoke.main(["--input", str(input_dir), "--out", str(tmp / "out"),
                             "--scoring-config", str(scoring_config),
                             "--new-scoring-config", str(new_scoring_config), "--schemas", str(SCHEMA_DIR),
                             "--target-date", BASE_DATE.isoformat()])
        conn = sqlite3.connect(tmp / "out" / "mock.sqlite3")
        self.addCleanup(conn.close)
        return conn

    def test_sp1_cli_drops_contract_violations(self) -> None:
        # SP-1（解決済み）: CLI は契約検証で違反した行を落とすので、違反した対話ログの本文は保存されない
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(SYNTHETIC_DIR / "invalid.jsonl", tmp)
        shutil.copy(SAMPLE_DIR / BENCHMARK_FIXTURE, tmp)
        conn = self._run_cli(tmp)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0], 0)

    def test_sp2_cli_scores_with_core_config(self) -> None:
        # SP-2（解決済み）: CLI は Core の score_one と渡した Config で採点する
        conn = self._run_cli(SAMPLE_DIR)
        versions = {v for (v,) in conn.execute("SELECT DISTINCT config_version FROM evaluations")}
        self.assertEqual(versions, {SCORING_YAML["config_version"]})

    def test_sp5_cli_benchmark_scores_with_core_config(self) -> None:
        # SP-5（解決済み）: CLI のベンチマーク回帰も、従来と最新の Config を使って Core で採点する（D-95）
        conn = self._run_cli(SAMPLE_DIR)
        rows = conn.execute("SELECT base_config_version, new_config_version FROM benchmark_runs").fetchall()
        self.assertEqual(rows, [(SCORING_YAML["config_version"], SCORING_FIVE_YAML["config_version"])] * 2)


if __name__ == "__main__":
    unittest.main()
