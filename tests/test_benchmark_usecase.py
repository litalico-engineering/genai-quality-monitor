"""ベンチマーク回帰（judge_change）の main（usecases.benchmark.run_judge_change）の単体テスト（D-95）。"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from typing import Any, Mapping

from genai_quality_monitor.core.config_validation import validate_scoring_config
from genai_quality_monitor.core.models import (
    BenchmarkKind,
    BenchmarkRunResult,
    ContentRecord,
    DetectionConfig,
    JudgeRequest,
    QcJudgement,
    RawJudgeResult,
)
from genai_quality_monitor.ports.judge_client import JudgeUnavailableError
from genai_quality_monitor.usecases.benchmark import run_judge_change
from tests.core_fixtures import yaml_s, yaml_s5
from tests.factories import pool_entry

BASE_DATE = date(2026, 11, 23)
EXECUTED_AT = datetime(2026, 11, 23, 3, 0, tzinfo=timezone.utc)
TRACE = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"


def _config(raw: dict[str, Any], version: str):
    raw["config_version"] = version
    raw["products"] = {}
    return validate_scoring_config(raw)


BASE = _config(yaml_s(), "v1")  # 従来の Config（三値）
NEW = _config(yaml_s5(), "v-judge")  # 最新の Config（五段階）


class _Pool:
    def __init__(self, entries) -> None:
        self.entries = list(entries)
        self.saved: list[BenchmarkRunResult] = []

    def sample_pool(self, limit, product_id=None, since=None):
        return self.entries[:limit]

    def save_run_result(self, result: BenchmarkRunResult) -> None:
        self.saved.append(result)


class _Contents:
    def __init__(self, trace_ids) -> None:
        self.trace_ids = set(trace_ids)

    def get(self, trace_id: str) -> ContentRecord | None:
        if trace_id not in self.trace_ids:
            return None
        return ContentRecord(trace_id=trace_id, product_id="product-a", message_id=None, model_id="m",
                             prompt_version=None, input_text="q", output_text="a", is_truncated=False,
                             timestamp_utc=EXECUTED_AT, target_date_jst=BASE_DATE)


class _Judge:
    def __init__(self, results: Mapping[str, RawJudgeResult]) -> None:
        self.results = results

    def evaluate(self, request: JudgeRequest) -> RawJudgeResult:
        if request.trace_id not in self.results:
            raise JudgeUnavailableError(f"生評価が fixture にありません: {request.trace_id}")
        return self.results[request.trace_id]


def _five_level(trace_id: str = TRACE) -> RawJudgeResult:
    labels = {"QC-01": 5, "QC-02": 4, "QC-03": 5, "QC-04": 3, "QC-05": 5}
    return RawJudgeResult(trace_id=trace_id, product_id="product-a", output_format="five_level",
                          qc_results={qc: QcJudgement(label=v) for qc, v in labels.items()},
                          evaluated_at_utc=EXECUTED_AT, judge_model_id="judge-new", judge_prompt_version="j2")


def _run(pool, contents, judge, new_scoring=NEW):
    return run_judge_change(pool, contents, judge, BASE, new_scoring, run_id="run-1",
                            executed_at_utc=EXECUTED_AT, detection=DetectionConfig(), base_date=BASE_DATE)


class RunJudgeChangeTest(unittest.TestCase):
    def test_bu01_new_judge_is_scored_with_new_config(self) -> None:
        # 従来は三値・最新は五段階。新しい生評価は最新の Config で採点され、基準は従来の版のまま
        pool = _Pool([pool_entry(TRACE, BASE_DATE)])
        r = _run(pool, _Contents([TRACE]), _Judge({TRACE: _five_level()}))
        self.assertEqual((r.skipped, r.scoring_errors), ([], []))
        self.assertEqual(len(r.runs), 1)
        run = r.runs[0]
        self.assertEqual(pool.saved, r.runs)
        self.assertEqual(run.kind, BenchmarkKind.JUDGE_CHANGE)
        self.assertEqual((run.base_config_version, run.new_config_version), ("v1", "v-judge"))
        self.assertEqual((run.new_judge_model_id, run.new_judge_prompt_version), ("judge-new", "j2"))
        self.assertEqual(run.base_adjusted_score, 3.5)  # 基準スコアはテストセットのまま（F8 まで）

    def test_bu02_without_new_config_base_config_is_used(self) -> None:
        # 最新の Config を省くと従来の Config で採点する（D-42）。五段階の生評価は形式の不一致になる
        pool = _Pool([pool_entry(TRACE, BASE_DATE)])
        r = _run(pool, _Contents([TRACE]), _Judge({TRACE: _five_level()}), new_scoring=None)
        self.assertEqual(r.runs, [])
        self.assertEqual(pool.saved, [])
        self.assertEqual(len(r.scoring_errors), 1)
        self.assertIn("出力形式が Config と一致しません（生評価: five_level, Config: ternary）", r.scoring_errors[0])

    def test_bu03_missing_content_is_skipped(self) -> None:
        r = _run(_Pool([pool_entry(TRACE, BASE_DATE)]), _Contents([]), _Judge({TRACE: _five_level()}))
        self.assertEqual(r.runs, [])
        self.assertEqual(r.skipped, [f"本文なし: {TRACE}"])

    def test_bu04_judge_unavailable_is_skipped(self) -> None:
        r = _run(_Pool([pool_entry(TRACE, BASE_DATE)]), _Contents([TRACE]), _Judge({}))
        self.assertEqual(r.runs, [])
        self.assertEqual(r.skipped, [f"Judge 不可: 生評価が fixture にありません: {TRACE}"])

    def test_bu05_entry_with_other_base_version_is_skipped(self) -> None:
        # 基準の版が従来の Config と違う件は、F8 で計算し直せるまでスキップ（D-95 の暫定）
        pool = _Pool([pool_entry(TRACE, BASE_DATE, config_version="v0")])
        r = _run(pool, _Contents([TRACE]), _Judge({TRACE: _five_level()}))
        self.assertEqual(r.runs, [])
        self.assertEqual(r.skipped, [f"基準の版が違う: {TRACE}（テストセット: v0, 従来の Config: v1）"])

    def test_bu06_each_entry_is_handled_independently(self) -> None:
        # スキップした件があっても、残りの件は比べる
        other = "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6C"
        pool = _Pool([pool_entry(TRACE, BASE_DATE), pool_entry(other, BASE_DATE)])
        r = _run(pool, _Contents([other]), _Judge({TRACE: _five_level(), other: _five_level(other)}))
        self.assertEqual([x.trace_id for x in r.runs], [other])
        self.assertEqual(r.skipped, [f"本文なし: {TRACE}"])


if __name__ == "__main__":
    unittest.main()
