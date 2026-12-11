"""AWS 依存箇所のモック（Adapters）を一通り動かして確認するスモークスクリプト。

契約検証・取り込み・スコア算出（usecases.ingest）と、ベンチマーク回帰（usecases.benchmark）は
本番の手順と Core を使う。異常検知・レポートは、まだ簡易判定のまま。

    uv run python -m genai_quality_monitor.cli.mock_smoke \
        --input data/mock_input/sample --out out/mock_smoke
"""

from __future__ import annotations

import argparse
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from ..adapters.contract_validator import ContractValidator, stage_valid_lines
from ..adapters.mock import (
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
from ..core.config_validation import validate_scoring_config
from ..core.models import Alert, AlertKind, DetectionConfig, Report, ReportTable
from ..core.retention import purge_cutoffs
from ..usecases.benchmark import run_judge_change
from ..usecases.ingest import content_record_from_invocation, run_ingest

DEFAULT_SCORING_CONFIG = Path("config/mock/scoring.yaml")
DEFAULT_NEW_SCORING_CONFIG = Path("config/mock/scoring_judge_five_level.yaml")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=Path("data/mock_input/sample"))
    parser.add_argument("--out", type=Path, default=Path("out/mock_smoke"))
    parser.add_argument("--scoring-config", type=Path, default=DEFAULT_SCORING_CONFIG,
                        help="スコア算出の Config（YAML）。ベンチマーク回帰では従来の Config")
    parser.add_argument("--new-scoring-config", type=Path, default=DEFAULT_NEW_SCORING_CONFIG,
                        help="ベンチマーク回帰で、新しい Judge の生評価を採点する最新の Config（YAML。D-95）")
    parser.add_argument("--schemas", type=Path, default=Path("schemas"), help="契約スキーマのフォルダ")
    parser.add_argument("--target-date", type=date.fromisoformat, default=date(2026, 11, 23),
                        help="基準日（JST の『昨日』）")
    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    db_path = args.out / "mock.sqlite3"
    db_path.unlink(missing_ok=True)
    conn = connect(db_path)
    ledger = SQLiteIngestLedger(conn)
    evaluations = SQLiteEvaluationRepository(conn)
    feedbacks = SQLiteFeedbackRepository(conn)
    benchmark = SQLiteBenchmarkRepository(conn)
    contents = SQLiteContentStore(conn)  # 既存基盤の S3 相当（本システムは読むだけ）

    # 1. 契約検証 → 取り込み → スコア算出（usecases.ingest）。benchmark 用 fixture は除外
    scoring = validate_scoring_config(yaml.safe_load(args.scoring_config.read_text(encoding="utf-8")))
    staged = args.out / "staged"
    shutil.rmtree(staged, ignore_errors=True)
    rejected = stage_valid_lines(args.input, staged, ContractValidator(args.schemas))
    print(f"[ContractValidator] 契約違反で落とした行 {len(rejected)} 件")
    for line in rejected:
        print(f"  {line}")
    result = run_ingest(
        LocalFileEventSource(staged), ledger, feedbacks, evaluations, benchmark, scoring,
        # 本文は既存基盤が入れるもの。モックではここで代わりに入れる（D-27）
        on_invocation=lambda p: contents.seed(content_record_from_invocation(p)),
    )
    ingested = ", ".join(f"{getattr(k, 'value', k)} {n}" for k, n in result.ingested.items())
    print(f"[Ingest] 取り込み {ingested} / 重複 {result.duplicates} 件 / "
          f"不正 {result.source_rejected} 件")
    print(f"[Scoring] 評価 {result.scored} 件を保存（Config {scoring.config_version}）/ "
          f"算出エラー {len(result.scoring_errors)} 件")
    for err in result.scoring_errors:
        print(f"  {err}")

    # 2. JudgeClient + BenchmarkRepository: ベンチマーク回帰（usecases.benchmark。D-95）
    new_scoring = validate_scoring_config(yaml.safe_load(args.new_scoring_config.read_text(encoding="utf-8")))
    judge = FixtureJudgeClient.from_jsonl(args.input / "benchmark_judge_results.jsonl")
    run_id = "smoke-run"
    det = DetectionConfig()
    bench = run_judge_change(
        benchmark, contents, judge, scoring, new_scoring, run_id=run_id,
        executed_at_utc=datetime.now(timezone.utc),  # 1回の実行で1つ（D-70）
        detection=det, base_date=args.target_date,
    )
    for reason in bench.skipped:
        print(f"[Benchmark] スキップ: {reason}")
    for err in bench.scoring_errors:
        print(f"[Benchmark] 算出エラー: {err}")
    runs = benchmark.list_run_results(run_id)
    cutoffs = purge_cutoffs(args.target_date + timedelta(days=1), det)  # 今日 = 基準日（JST の昨日）の翌日
    print(f"[Benchmark] 回帰結果 {len(runs)} 件（Config {scoring.config_version} → {new_scoring.config_version}）/ "
          f"90日超の削除 {benchmark.purge_before(cutoffs.benchmark_pool)} 件")
    print(f"[Retention] 1年超の削除: 評価 {evaluations.purge_before(cutoffs.evaluations)} 件 / "
          f"フィードバック {feedbacks.purge_before(cutoffs.feedbacks)} 件")

    # 3. Notifier: 固定のアラートで通知の見た目を確認
    joined = feedbacks.list_evaluations_with_feedback(args.target_date, args.target_date)
    zero = sum(j.evaluation.hard_gate_triggered for j in joined)
    alerts = []
    if joined and zero / len(joined) > 0.03:
        alerts.append(Alert(AlertKind.HARD_GATE_SPIKE, args.target_date, zero / len(joined), 0.03,
                            None, f"即0点 {zero}/{len(joined)}（スモーク用の簡易判定）"))
    ConsoleNotifier().notify(alerts)

    # 4. ReportWriter
    report = Report(
        title="品質レポート（モックのスモーク確認）",
        target_date=args.target_date,
        summary=(f"有効件数 {len(joined)}", "アラートは簡易判定"),
        alerts=tuple(alerts),
        tables=(
            ReportTable("evaluations", "評価と人間フィードバック",
                        ("trace_id", "adjusted_score", "hard_gate", "feedback", "comment"),
                        tuple({"trace_id": j.evaluation.trace_id,
                               "adjusted_score": j.evaluation.adjusted_score,
                               "hard_gate": j.evaluation.hard_gate_triggered,
                               "feedback": ",".join(f.rating for f in j.feedbacks),
                               "comment": " / ".join(f.comment or "" for f in j.feedbacks)}
                              for j in joined)),
            ReportTable("benchmark", "ベンチマーク比較",
                        ("trace_id", "base", "new", "diff"),
                        tuple({"trace_id": r.trace_id, "base": r.base_adjusted_score,
                               "new": r.new_adjusted_score, "diff": r.diff} for r in runs)),
        ),
    )
    for path in MarkdownCsvReportWriter(args.out).write(report):
        print(f"[ReportWriter] {path}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
