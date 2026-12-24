"""架空データを、契約検証 → 取り込み → スコア化 → 保存まで通して流すコマンド。

リポジトリの直下で実行する: python -m genai_quality_monitor.cli.run
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from ..adapters.contract_validator import ContractValidator, FileValidation, validate_file
from ..adapters.judge_results import JudgeResultError, read_judge_results
from ..adapters.scoring_config import ScoringConfigError, read_scoring_config
from ..adapters.sqlite.invocations import SaveError, connect
from ..usecases.evaluate import EvaluateResult, evaluate
from ..usecases.ingest import IngestResult, ingest


def main(argv: Sequence[str] | None = None) -> int:
    """契約違反や評価エラーがあっても 0。スコア設定か Judge の結果が壊れていれば、何も書かずに 1。

    保存できない記録があったときも 1。その前の記録は残り、後ろの記録の保存と評価はしない（P11）。
    """
    args = _parse_args(argv)
    # DB に触る前に読み終える。接続するだけでもファイルとテーブルができるため
    try:
        config = read_scoring_config(args.config)
        judge_results = read_judge_results(args.judge_results, config.default.normalization)
    except (ScoringConfigError, JudgeResultError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    validation = validate_file(args.events, ContractValidator(args.schemas))
    # 取り込みの前に出す。後にすると、保存で止まったとき（P11）に契約違反に気づけない
    _print_validation(validation)
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(args.db)) as conn:
        try:
            ingested = ingest(conn, validation.accepted)
        except SaveError as e:
            print(f"エラー: {e}", file=sys.stderr)
            return 1
        evaluated = evaluate(conn, judge_results, config)
    _print_report(ingested, evaluated)
    return 0


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="架空データを評価して SQLite に保存する")
    for name, default, description in (
        ("--events", "data/mock_input/events.jsonl", "届いたイベント（JSONL）"),
        ("--judge-results", "data/mock_input/judge_results.jsonl", "Judge の結果（JSONL）"),
        ("--config", "config/mock/scoring.yaml", "スコア設定（YAML）"),
        ("--schemas", "schemas", "契約スキーマのフォルダ"),
        ("--db", "out/mock.db", "保存先の SQLite。無ければ作る"),
    ):
        parser.add_argument(
            name, type=Path, default=Path(default), help=f"{description}。既定は {default}"
        )
    return parser.parse_args(argv)


def _print_validation(validation: FileValidation) -> None:
    print(
        f"契約検証: 通過 {len(validation.accepted)} / 違反 {len(validation.rejected)}"
        f" / 対象外 {len(validation.out_of_scope)}"
    )
    if validation.rejected:
        print("契約違反:")
    for line in validation.rejected:
        for violation in line.violations:
            print(f"  {line.lineno}行目 {violation.path}: {violation.message}")


def _print_report(ingested: IngestResult, evaluated: EvaluateResult) -> None:
    for label, counts in (
        ("LLM呼び出し記録", ingested.invocations),
        ("人間フィードバック", ingested.feedbacks),
    ):
        print(f"{label}: 保存 {counts.saved} / 重複 {counts.duplicates}")
    print(
        f"評価: 保存 {evaluated.evaluated} / 入出力がそろわない {evaluated.incomplete}"
        f" / エラー {len(evaluated.errors)}"
    )
    if evaluated.errors:
        problem_count = sum(len(error.problems) for error in evaluated.errors)
        print(f"評価エラー（記録 {len(evaluated.errors)} 件・問題 {problem_count} 件）:")
    for error in evaluated.errors:
        for problem in error.problems:
            qc = f" qc_id={problem.qc_id}" if problem.qc_id else ""
            print(f"  {problem.kind} trace_id={error.trace_id}{qc}")


if __name__ == "__main__":
    sys.exit(main())
