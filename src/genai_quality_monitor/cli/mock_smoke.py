"""AWS 依存箇所のモック（Adapters）を一通り動かして確認するスモークスクリプト。

契約検証・取り込み・スコア算出は本番の手順（usecases.ingest）と Core を使う。
ベンチマーク回帰・異常検知・レポートは、まだ仮の値と簡易判定のまま（SP-5）。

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
from ..core.models import (
    Alert,
    AlertKind,
    BenchmarkKind,
    BenchmarkRunResult,
    DetectionConfig,
    JudgeRequest,
    Report,
    ReportTable,
)
from ..core.retention import pool_since, purge_cutoffs
from ..core.rounding import diff_for_compare
from ..usecases.ingest import content_record_from_invocation, run_ingest

DEFAULT_SCORING_CONFIG = Path("config/mock/scoring.yaml")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=Path("data/mock_input/sample"))
    parser.add_argument("--out", type=Path, default=Path("out/mock_smoke"))
    parser.add_argument("--scoring-config", type=Path, default=DEFAULT_SCORING_CONFIG,
                        help="スコア算出の Config（YAML）")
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

    # 2. JudgeClient + BenchmarkRepository: ベンチマーク回帰
    judge = FixtureJudgeClient.from_jsonl(args.input / "benchmark_judge_results.jsonl")
    five = {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}
    run_id = "smoke-run"
    executed_at = datetime.now(timezone.utc)  # 1回の実行で1つ（D-70）
    det = DetectionConfig()
    for entry in benchmark.sample_pool(10, since=pool_since(args.target_date, det)):
        content = contents.get(entry.trace_id)
        if content is None:
            print(f"[ContentStore] 本文が見つからない（TTL 切れ等）ためスキップ: {entry.trace_id}")
            continue
        try:
            jr = judge.evaluate(JudgeRequest(entry.trace_id, entry.product_id,
                                             content.input_text, content.output_text, entry.message_id))
        except Exception as e:  # JudgeUnavailableError
            print(f"[JudgeClient] スキップ: {e}")
            continue
        new_score = min(five[j.label] for j in jr.qc_results.values())  # 仮の値
        benchmark.save_run_result(BenchmarkRunResult(
            run_id=run_id,
            trace_id=entry.trace_id,
            product_id=entry.product_id,
            kind=BenchmarkKind.JUDGE_CHANGE,
            executed_at_utc=executed_at,
            base_adjusted_score=entry.base_adjusted_score,
            new_adjusted_score=new_score,
            base_flat_score=entry.base_flat_score,
            new_flat_score=new_score,  # 仮の値（フラットも同じにしておく）
            diff=diff_for_compare(new_score, entry.base_adjusted_score),
            flat_diff=diff_for_compare(new_score, entry.base_flat_score),
            base_config_version=entry.config_version,
            new_config_version="placeholder",
            new_judge_model_id=jr.judge_model_id,
            new_judge_prompt_version=jr.judge_prompt_version,
        ))
    runs = benchmark.list_run_results(run_id)
    cutoffs = purge_cutoffs(args.target_date + timedelta(days=1), det)  # 今日 = 基準日（JST の昨日）の翌日
    print(f"[Benchmark] 回帰結果 {len(runs)} 件 / 90日超の削除 "
          f"{benchmark.purge_before(cutoffs.benchmark_pool)} 件")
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
        summary=(f"有効件数 {len(joined)}", "ベンチマーク回帰とアラートは仮の値・簡易判定（SP-5）"),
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
