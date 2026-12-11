"""通しテスト: 生 JSONL → 契約検証 → 取り込み → スコア算出 → 集計・検知 → ベンチマーク → 通知・レポート。

Core と mock の Adapters を、本番の main がつなぐはずの順に1本でつないで流す。つなぎ方（_Pipeline）は
まだ本番コードに無いので、テストの中に置く。各段の件数と、止まった段・飛ばした理由を PipelineResult に残す。

止まる箇所（docs/test/e2e_stop_points.md の SP-1〜SP-5）は expectedFailure で示す。直ったら
unexpected success で気づけるので、そのときに expectedFailure を外し、一覧も更新する。
"""

from __future__ import annotations

import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from genai_quality_monitor.adapters.contract_validator import ContractValidator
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
from genai_quality_monitor.core.benchmark import compare_with_baseline
from genai_quality_monitor.core.calibration import build_thumbs_down_rows
from genai_quality_monitor.core.config_validation import validate_detection_config, validate_scoring_config
from genai_quality_monitor.core.conversion import resolve_product_config
from genai_quality_monitor.core.detection import detect
from genai_quality_monitor.core.errors import ScoringError
from genai_quality_monitor.core.judge_result import parse_judge_result
from genai_quality_monitor.core.models import (
    AlertKind,
    BenchmarkKind,
    BenchmarkPoolEntry,
    ContentRecord,
    DailyReportInput,
    EvaluationRecord,
    EventType,
    FeedbackRecord,
    JudgeRequest,
    RunContext,
)
from genai_quality_monitor.core.report import build_daily_report
from genai_quality_monitor.core.retention import pool_since
from genai_quality_monitor.core.scoring import score_one
from genai_quality_monitor.core.timeutil import parse_utc, target_date_jst
from genai_quality_monitor.ports.judge_client import JudgeUnavailableError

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
    notified: str = ""
    report_paths: list[str] = field(default_factory=list)
    stopped_at: str | None = None


class _Pipeline:
    """本番の main がつなぐはずの順に、Core と mock の Adapters を呼ぶ。"""

    def __init__(self, input_dir: Path, work_dir: Path) -> None:
        self.input_dir = input_dir
        self.work_dir = work_dir
        self.scoring = validate_scoring_config(SCORING_YAML)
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
            staged = self._validate_contract()
            self._ingest(staged)
            if self.result.scored == 0:
                self.result.stopped_at = "score: 評価が1件もできない（judge_result が無いか、すべて算出エラー）"
                return self.result
            runs = self._benchmark(base_date)
            self._detect_and_report(base_date, runs)
            return self.result
        finally:
            self.conn.close()

    # 1. 契約検証: 違反した行は取り込まない（LocalFileEventSource は検証しない設計のため、その手前で落とす）
    def _validate_contract(self) -> Path:
        validator = ContractValidator(SCHEMA_DIR)
        staged = self.work_dir / "staged"
        staged.mkdir()
        for file in sorted(self.input_dir.glob("*.jsonl")):
            if file.name.startswith("benchmark_"):
                continue
            kept: list[str] = []
            for lineno, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    violations = validator.validate(json.loads(line))
                except json.JSONDecodeError as e:
                    self.result.contract_rejected.append(f"{file.name}:{lineno} (root) {e.msg}")
                    continue
                if violations:
                    self.result.contract_rejected.extend(
                        f"{file.name}:{lineno} {v.path or '(root)'} {v.message}" for v in violations
                    )
                    continue
                kept.append(line)
            (staged / file.name).write_text("".join(f"{x}\n" for x in kept), encoding="utf-8")
        return staged

    # 2. 取り込み → 3. スコア算出（Core の score_one）
    def _ingest(self, staged: Path) -> None:
        source = LocalFileEventSource(staged)
        order = (EventType.LLM_INVOCATION, EventType.FEEDBACK, EventType.JUDGE_RESULT)
        invocations: dict[str, dict] = {}
        for etype in order:
            events = list(source.read(etype))
            self.result.source_rejected += len(source.rejected)
            for ev in events:
                if not self.ledger.mark_ingested(ev.idempotency_key, ev.event_type):
                    self.result.duplicates += 1
                    continue
                self.result.ingested[etype] = self.result.ingested.get(etype, 0) + 1
                p = ev.payload
                if etype == EventType.LLM_INVOCATION:
                    invocations[p["identity"]["trace_id"]] = p
                    self._seed_content(p)
                elif etype == EventType.FEEDBACK:
                    self._save_feedback(ev.idempotency_key, p)
                else:
                    self._score(ev.idempotency_key, p, invocations)

    def _seed_content(self, p: dict) -> None:
        ts = parse_utc(p["timestamp"])
        content = p.get("content") or {}
        self.contents.seed(ContentRecord(
            trace_id=p["identity"]["trace_id"], product_id=p["identity"]["product_id"],
            message_id=p["identity"].get("message_id"), model_id=p["model"]["model_id"],
            prompt_version=p["model"].get("prompt_version"),
            input_text=content.get("input_text"), output_text=content.get("output_text"),
            is_truncated=bool(content.get("is_truncated", False)),
            timestamp_utc=ts, target_date_jst=target_date_jst(ts),
        ))

    def _save_feedback(self, key: str, p: dict) -> None:
        ts = parse_utc(p["timestamp"])
        self.feedbacks.save(FeedbackRecord(
            idempotency_key=key, product_id=p["identity"]["product_id"],
            message_id=p["identity"]["message_id"], trace_id=p["identity"].get("trace_id"),
            rating=p["feedback"]["rating"], comment=p["feedback"].get("comment"),
            category=p["feedback"].get("category"), timestamp_utc=ts, target_date_jst=target_date_jst(ts),
        ))

    def _score(self, key: str, p: dict, invocations: dict[str, dict]) -> None:
        raw = parse_judge_result(p)
        outcome = score_one(raw, resolve_product_config(self.scoring, raw.product_id))
        if isinstance(outcome, ScoringError):
            self.result.scoring_errors.append(f"{outcome.trace_id} {outcome.kind} {outcome.detail}")
            return
        inv = invocations.get(raw.trace_id, {})
        ts = parse_utc(inv["timestamp"]) if inv else raw.evaluated_at_utc
        qc_scores = {qc: s for qc, s in outcome.qc_scores.items() if s is not None}
        r = outcome.result
        record = EvaluationRecord(
            trace_id=raw.trace_id, message_id=raw.message_id, product_id=raw.product_id,
            idempotency_key=key, evaluated_at_utc=ts, target_date_jst=target_date_jst(ts),
            adjusted_score=r.adjusted_score, flat_score=r.flat_score, hard_gate_triggered=r.hard_gate_triggered,
            adjusted_score_unclamped=r.adjusted_score_unclamped, flat_score_unclamped=r.flat_score_unclamped,
            qc_raw_labels={qc: j.label for qc, j in raw.qc_results.items()}, qc_scores=qc_scores,
            qc_reasons={qc: j.reason for qc, j in raw.qc_results.items()}, qc_eligible=outcome.qc_eligible,
            config_version=outcome.config_version,
            judge_model_id=raw.judge_model_id, judge_prompt_version=raw.judge_prompt_version,
            model_id=inv.get("model", {}).get("model_id"),
            prompt_version=inv.get("model", {}).get("prompt_version"),
        )
        self.evaluations.save(record)
        self.benchmark.save_pool_entry(BenchmarkPoolEntry(
            trace_id=record.trace_id, message_id=record.message_id, product_id=record.product_id,
            target_date_jst=record.target_date_jst, stored_at_utc=raw.evaluated_at_utc,
            base_adjusted_score=r.adjusted_score, base_flat_score=r.flat_score, base_qc_scores=qc_scores,
            config_version=outcome.config_version, model_id=record.model_id, prompt_version=record.prompt_version,
        ))
        self.result.scored += 1

    # 4. ベンチマーク回帰（Judge の差し替え）。fixture が無い・足りない分は飛ばして理由を残す
    def _benchmark(self, base_date: date) -> list:
        fixture = self.input_dir / BENCHMARK_FIXTURE
        if not fixture.exists():
            self.result.benchmark_skipped.append(f"fixture なし: {fixture.name}")
            return []
        judge = FixtureJudgeClient.from_jsonl(fixture)
        runs = []
        for entry in self.benchmark.sample_pool(10, since=pool_since(base_date, self.detection)):
            content = self.contents.get(entry.trace_id)
            if content is None:
                self.result.benchmark_skipped.append(f"本文なし: {entry.trace_id}")
                continue
            try:
                raw = judge.evaluate(JudgeRequest(entry.trace_id, entry.product_id,
                                                  content.input_text, content.output_text, entry.message_id))
            except JudgeUnavailableError as e:
                self.result.benchmark_skipped.append(f"Judge 不可: {e}")
                continue
            scored = score_one(raw, resolve_product_config(self.scoring, raw.product_id))
            if isinstance(scored, ScoringError):
                self.result.benchmark_skipped.append(f"算出エラー: {scored.detail}")
                continue
            ctx = RunContext(run_id="e2e-run", kind=BenchmarkKind.JUDGE_CHANGE, executed_at_utc=EXECUTED_AT,
                             new_judge_model_id=raw.judge_model_id, new_judge_prompt_version=raw.judge_prompt_version)
            run = compare_with_baseline(entry, scored, ctx)
            self.benchmark.save_run_result(run)
            runs.append(run)
        self.result.benchmark_runs = len(runs)
        return runs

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

    @unittest.expectedFailure
    def test_sp5_benchmark_runs_at_least_once(self) -> None:
        # SP-5: fixture の新 Judge は five_level だが、採点の Config は ternary の1つだけ。
        # 新 Judge 用の Config を選ぶ手段が無く、score_one が出力形式の不一致で算出エラーにする
        self.assertGreaterEqual(self.r.benchmark_runs, 1)

    @unittest.expectedFailure
    def test_sp4_every_pool_entry_is_rejudged(self) -> None:
        # SP-4: benchmark_judge_results.jsonl に1件分（…C6B）しか無く、…C6C が「Judge 不可」で飛ばされる
        self.assertEqual(self.r.benchmark_skipped, [])


class EndToEndSyntheticTest(unittest.TestCase):
    """synthetic 入力では、契約検証が働くことと、どこで止まるかを示す。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.r = _run(SYNTHETIC_DIR)

    def test_e2e05_contract_violations_are_dropped_before_ingest(self) -> None:
        rejected_lines = {x.split(" ")[0] for x in self.r.contract_rejected}
        self.assertEqual(len([x for x in rejected_lines if x.startswith("invalid.jsonl:")]), 9)
        self.assertFalse(any(x.startswith("valid.jsonl:") for x in rejected_lines), rejected_lines)

    def test_e2e06_duplicates_are_ingested_once(self) -> None:
        self.assertGreater(self.r.duplicates, 0)

    @unittest.expectedFailure
    def test_sp3_synthetic_reaches_report(self) -> None:
        # SP-3: synthetic に judge_result も benchmark 用 fixture も無く、スコア算出の段で止まる
        self.assertIsNone(self.r.stopped_at)


class MockSmokeCliTest(unittest.TestCase):
    """いまある CLI（mock_smoke）が、上の通しの流れとどこで食い違うか。"""

    def _run_cli(self, input_dir: Path) -> sqlite3.Connection:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with redirect_stdout(io.StringIO()):
            mock_smoke.main(["--input", str(input_dir), "--out", str(tmp / "out"),
                             "--target-date", BASE_DATE.isoformat()])
        conn = sqlite3.connect(tmp / "out" / "mock.sqlite3")
        self.addCleanup(conn.close)
        return conn

    @unittest.expectedFailure
    def test_sp1_cli_drops_contract_violations(self) -> None:
        # SP-1: CLI は契約検証をせずに取り込むので、違反した対話ログの本文まで保存される
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(SYNTHETIC_DIR / "invalid.jsonl", tmp)
        shutil.copy(SAMPLE_DIR / BENCHMARK_FIXTURE, tmp)
        conn = self._run_cli(tmp)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0], 0)

    @unittest.expectedFailure
    def test_sp2_cli_scores_with_core_config(self) -> None:
        # SP-2: CLI は仮の値（_PLACEHOLDER_SCORE）で採点し、Core の score_one も Config も使わない
        conn = self._run_cli(SAMPLE_DIR)
        versions = {v for (v,) in conn.execute("SELECT DISTINCT config_version FROM evaluations")}
        self.assertEqual(versions, {SCORING_YAML["config_version"]})


if __name__ == "__main__":
    unittest.main()
