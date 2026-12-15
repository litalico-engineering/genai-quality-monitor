"""AWS 依存箇所のモック（Adapters）を一通り動かして確認するスモークスクリプト。

契約検証・取り込み・スコア算出（usecases.ingest）、ベンチマーク回帰（usecases.benchmark）、
集計・劣化検知・レポート・通知（usecases.daily）は、本番の手順と Core を使う。
止まったプロダクトがあれば終了コード 1 で終える（D-35・D-96）。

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
from ..core.models import DetectionConfig
from ..core.retention import purge_cutoffs
from ..usecases.benchmark import run_judge_change
from ..usecases.daily import run_daily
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
        LocalFileEventSource(staged), ledger, feedbacks, evaluations, benchmark, scoring, contents,
        # 本文は既存基盤が入れるもの。モックではここで代わりに入れる（D-27）
        on_invocation=lambda p: contents.seed(content_record_from_invocation(p)),
    )
    ingested = ", ".join(f"{getattr(k, 'value', k)} {n}" for k, n in result.ingested.items())
    print(f"[Ingest] 取り込み {ingested} / 重複 {result.duplicates} 件 / "
          f"不正 {result.source_rejected} 件 / 紐付けで落とした行 {len(result.linkage_rejected)} 件")
    for line in result.linkage_rejected:
        print(f"  {line}")
    print(f"[Ingest] 評価の無い人間評価 {result.feedback_without_evaluation} 件（集計・レポートに出ない）")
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

    # 3. 集計 → 劣化検知 → レポート → 通知（usecases.daily。D-96）
    daily = run_daily(feedbacks, benchmark, ConsoleNotifier(), MarkdownCsvReportWriter(args.out),
                      detection=det, base_date=args.target_date)
    print(f"[Daily] プロダクト {len(daily.products)} 件 / 止まったプロダクト {len(daily.failed)} 件")
    for path in daily.report_paths:
        print(f"[ReportWriter] {path}")
    for product_id, (kind, message) in daily.failed.items():
        print(f"[Daily] 失敗: {product_id} {kind}: {message}")
    conn.close()
    return 1 if daily.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
