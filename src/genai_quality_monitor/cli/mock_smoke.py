"""AWS 依存箇所のモック（Adapters）を一通り動かして確認するスモークスクリプト。

スコア算出・異常検知などの Core ロジックはまだ無いため、スコアやアラートは
固定値を使う。目的は各モックが単体で動くことの確認。

    uv run python -m genai_quality_monitor.cli.mock_smoke \
        --input data/mock_input/sample --out out/mock_smoke
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ..adapters.mock import (
    ConsoleNotifier,
    FixtureJudgeClient,
    LocalFileEventSource,
    MarkdownCsvReportWriter,
    SQLiteAlertRepository,
    SQLiteBenchmarkRepository,
    SQLiteContentStore,
    SQLiteEvaluationRepository,
    SQLiteFeedbackRepository,
    SQLiteIngestLedger,
    connect,
)
from ..core.judge_result import parse_judge_result
from ..core.models import (
    Alert,
    AlertKind,
    BenchmarkKind,
    BenchmarkPoolEntry,
    BenchmarkRunResult,
    ContentRecord,
    EvaluationRecord,
    EventType,
    FeedbackRecord,
    JudgeRequest,
    Report,
    ReportTable,
)
from ..core.timeutil import parse_utc, target_date_jst
from ..ports.judge_client import JudgeUnavailableError

# Core 未実装のための仮の正規化（三値のみ）。本実装では変換アダプタ Config を使う
_PLACEHOLDER_SCORE = {"OK": 4.0, "warning": 2.0, "critical": 0.0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=Path("data/mock_input/sample"))
    parser.add_argument("--out", type=Path, default=Path("out/mock_smoke"))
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

    # 1. EventSource: 生イベントの読み込み（benchmark 用 fixture は除外）
    source = LocalFileEventSource(
        *[p for p in sorted(args.input.glob("*.jsonl")) if not p.name.startswith("benchmark_")]
    )
    # 評価に回答側モデル情報を付けるため、対話ログ → フィードバック → Judge 評価 の順に処理する
    events = [
        ev
        for etype in (EventType.LLM_INVOCATION, EventType.FEEDBACK, EventType.JUDGE_RESULT)
        for ev in source.read(etype)
    ]
    print(f"[EventSource] 読み込み {len(events)} 件 / 不正 {len(source.rejected)} 件")

    invocations: dict[str, dict] = {}
    judged = 0
    for ev in events:
        if not ledger.mark_ingested(ev.idempotency_key, ev.event_type):
            continue
        p = ev.payload
        if ev.event_type == EventType.LLM_INVOCATION:
            invocations[p["identity"]["trace_id"]] = p
            # 既存基盤の Ingest が S3 に本文を保存する動きをモックで再現する
            ts = parse_utc(p["timestamp"])
            content = p.get("content") or {}
            contents.seed(ContentRecord(
                trace_id=p["identity"]["trace_id"], product_id=p["identity"]["product_id"],
                message_id=p["identity"].get("message_id"), model_id=p["model"]["model_id"],
                prompt_version=p["model"].get("prompt_version"),
                input_text=content.get("input_text"), output_text=content.get("output_text"),
                is_truncated=bool(content.get("is_truncated", False)),
                timestamp_utc=ts, target_date_jst=target_date_jst(ts),
            ))
        elif ev.event_type == EventType.FEEDBACK:
            ts = parse_utc(p["timestamp"])
            feedbacks.save(FeedbackRecord(
                idempotency_key=ev.idempotency_key, product_id=p["identity"]["product_id"],
                message_id=p["identity"]["message_id"], trace_id=p["identity"].get("trace_id"),
                rating=p["feedback"]["rating"], comment=p["feedback"].get("comment"),
                category=p["feedback"].get("category"), timestamp_utc=ts,
                target_date_jst=target_date_jst(ts),
            ))
        elif ev.event_type == EventType.JUDGE_RESULT:
            jr = parse_judge_result(p)
            scores = {qc: _PLACEHOLDER_SCORE[j.label] for qc, j in jr.qc_results.items()}
            hard_gate = min(scores.values()) == 0.0
            score = 0.0 if hard_gate else min(scores.values())  # 仮の値
            inv = invocations.get(jr.trace_id, {})
            ts = parse_utc(inv["timestamp"]) if inv else jr.evaluated_at_utc
            record = EvaluationRecord(
                trace_id=jr.trace_id, message_id=jr.message_id, product_id=jr.product_id,
                idempotency_key=ev.idempotency_key, evaluated_at_utc=ts, target_date_jst=target_date_jst(ts),
                adjusted_score=score, flat_score=score, hard_gate_triggered=hard_gate,
                qc_raw_labels={qc: j.label for qc, j in jr.qc_results.items()},
                qc_scores=scores, qc_reasons={qc: j.reason for qc, j in jr.qc_results.items()},
                qc_eligible={qc: True for qc in scores}, config_version="placeholder",
                judge_model_id=jr.judge_model_id, judge_prompt_version=jr.judge_prompt_version,
                model_id=inv.get("model", {}).get("model_id"),
                prompt_version=inv.get("model", {}).get("prompt_version"),
            )
            evaluations.save(record)
            benchmark.save_pool_entry(BenchmarkPoolEntry(
                trace_id=record.trace_id, message_id=record.message_id,
                product_id=record.product_id, target_date_jst=record.target_date_jst,
                stored_at_utc=jr.evaluated_at_utc, base_adjusted_score=score,
                base_flat_score=score, base_qc_scores=scores, config_version="placeholder",
                model_id=record.model_id, prompt_version=record.prompt_version,
            ))
            judged += 1
    reinserted = sum(ledger.mark_ingested(e.idempotency_key, e.event_type) for e in events)
    print(f"[Repository] 評価 {judged} 件を保存 / 同じイベントを再投入して新規扱いになった件数: "
          f"{reinserted}（0 なら重複排除が効いている）")

    # 2. BenchmarkRepository: ベンチマーク回帰（テストセットから2通りの比較ができることを確認）
    test_set = benchmark.sample_pool(10, since=args.target_date - timedelta(days=89))

    # 2-a. Config 変更: 保存済みの Judge 生評価（集計用DB）を新しい Config でスコア化し直す
    new_config = {"OK": 4.0, "warning": 2.5, "critical": 0.0}  # 仮の「新 Config」
    config_run = "smoke-config-run"
    for entry in test_set:
        record = evaluations.get(entry.trace_id)
        if record is None:
            print(f"[EvaluationRepository] 生評価が見つからないためスキップ: {entry.trace_id}")
            continue
        new_score = min(new_config[label] for label in record.qc_raw_labels.values())  # 仮の値
        benchmark.save_run_result(BenchmarkRunResult(
            config_run, entry.trace_id, BenchmarkKind.CONFIG_CHANGE, entry.base_adjusted_score,
            new_score, datetime.now(timezone.utc), entry.config_version, "placeholder-v2",
        ))

    # 2-b. Judge 変更: 本文を（架空の）Judge に送り直し、新しい生評価でスコア化する
    judge = FixtureJudgeClient.from_jsonl(args.input / "benchmark_judge_results.jsonl")
    five = {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}
    judge_run = "smoke-judge-run"
    for entry in test_set:
        content = contents.get(entry.trace_id)
        if content is None:
            print(f"[ContentStore] 本文が見つからない（TTL 切れ等）ためスキップ: {entry.trace_id}")
            continue
        try:
            jr = judge.evaluate(JudgeRequest(entry.trace_id, entry.product_id,
                                             content.input_text, content.output_text, entry.message_id))
        except JudgeUnavailableError as e:
            print(f"[JudgeClient] スキップ: {e}")
            continue
        new_score = min(five[j.label] for j in jr.qc_results.values())  # 仮の値
        benchmark.save_run_result(BenchmarkRunResult(
            judge_run, entry.trace_id, BenchmarkKind.JUDGE_CHANGE, entry.base_adjusted_score,
            new_score, datetime.now(timezone.utc), entry.config_version, entry.config_version,
            new_judge_model_id=jr.judge_model_id, new_judge_prompt_version=jr.judge_prompt_version,
        ))

    runs = [*benchmark.list_run_results(config_run), *benchmark.list_run_results(judge_run)]
    print(f"[Benchmark] テストセット {len(test_set)} 件 / 回帰結果 Config 変更 "
          f"{sum(r.kind == BenchmarkKind.CONFIG_CHANGE for r in runs)} 件・Judge 変更 "
          f"{sum(r.kind == BenchmarkKind.JUDGE_CHANGE for r in runs)} 件 / 90日超の削除 "
          f"{benchmark.purge_before(args.target_date - timedelta(days=89))} 件")
    one_year_ago = args.target_date - timedelta(days=364)
    print(f"[Retention] 1年超の削除: 評価 {evaluations.purge_before(one_year_ago)} 件 / "
          f"フィードバック {feedbacks.purge_before(one_year_ago)} 件")

    # 3. AlertRepository + Notifier: プロダクトごとの簡易アラートを保存して通知の見た目を確認
    joined = feedbacks.list_evaluations_with_feedback(args.target_date, args.target_date)
    alert_repo = SQLiteAlertRepository(conn)
    alerts = []
    for product_id in sorted({j.evaluation.product_id for j in joined}):  # プロダクトはデータから決める
        rows = [j for j in joined if j.evaluation.product_id == product_id]
        zero = sum(j.evaluation.hard_gate_triggered for j in rows)
        day_alerts = []
        if zero / len(rows) > 0.03:
            day_alerts.append(Alert(AlertKind.HARD_GATE_SPIKE, args.target_date, zero / len(rows), 0.03,
                                    product_id, f"即0点 {zero}/{len(rows)}（スモーク用の簡易判定）"))
        alert_repo.replace_for_day(args.target_date, product_id, day_alerts)
        alerts.extend(day_alerts)
    ConsoleNotifier().notify(alerts)
    history = alert_repo.list_by_date_range(args.target_date - timedelta(days=13), args.target_date)
    print(f"[AlertRepository] 直近14日のアラート履歴 {len(history)} 件 / 1年超の削除 "
          f"{alert_repo.purge_before(args.target_date - timedelta(days=364))} 件")

    # 4. ReportWriter
    report = Report(
        title="品質レポート（モックのスモーク確認）",
        target_date=args.target_date,
        summary=(f"有効件数 {len(joined)}", "スコアは Core 未実装のための仮の値"),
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
                        ("kind", "trace_id", "base", "new", "diff"),
                        tuple({"kind": r.kind.value, "trace_id": r.trace_id,
                               "base": r.base_adjusted_score, "new": r.new_adjusted_score,
                               "diff": r.diff} for r in runs)),
        ),
    )
    for path in MarkdownCsvReportWriter(args.out).write(report):
        print(f"[ReportWriter] {path}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
