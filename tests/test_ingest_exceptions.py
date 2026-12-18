"""取り込みの例外ケース（docs/notes/ingest-exceptions の 2-a〜4-j）を、契約データ4件を変えて確かめる。

入力は data/mock_input/core_walkthrough/ の4件。各ケースは、その行を1か所だけ変えたものを一時フォルダに書き、
mock_smoke と同じ順（stage_valid_lines → LocalFileEventSource → run_ingest）で流す。
紐付け（D-98）のケースは tests/test_ingest_linkage.py にある。
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from genai_quality_monitor.adapters.contract_validator import ContractValidator, stage_valid_lines
from genai_quality_monitor.adapters.mock import (
    LocalFileEventSource,
    SQLiteBenchmarkRepository,
    SQLiteContentStore,
    SQLiteEvaluationRepository,
    SQLiteFeedbackRepository,
    SQLiteIngestLedger,
    connect,
)
from genai_quality_monitor.core.config_validation import validate_scoring_config
from genai_quality_monitor.core.models import ScoringConfig
from genai_quality_monitor.usecases.ingest import IngestResult, content_record_from_invocation, run_ingest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
INPUT_DIR = ROOT / "data" / "mock_input" / "core_walkthrough"
SCORING_RAW = yaml.safe_load((ROOT / "config" / "mock" / "scoring.yaml").read_text(encoding="utf-8"))
SCORING = validate_scoring_config(SCORING_RAW)


def _rows(name: str) -> list[dict]:
    return [json.loads(x) for x in (INPUT_DIR / name).read_text(encoding="utf-8").splitlines() if x.strip()]


INV, FB, JR = _rows("llm_invocations.jsonl"), _rows("feedbacks.jsonl"), _rows("judge_results.jsonl")


def _changed(row: dict, **changes) -> dict:
    """row の写しを返す。キーは "identity.trace_id" のように . でたどる。"""
    r = copy.deepcopy(row)
    for path, value in changes.items():
        *parents, leaf = path.split(".")
        target = r
        for k in parents:
            target = target[k]
        target[leaf] = value
    return r


class _Run:
    """1つの DB に対して、契約検証 → 取り込みを何度でも動かす。"""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = connect()
        self.contents = SQLiteContentStore(self.conn)
        self.ledger = SQLiteIngestLedger(self.conn)
        self.feedbacks = SQLiteFeedbackRepository(self.conn)
        self.evaluations = SQLiteEvaluationRepository(self.conn)
        self.validator = ContractValidator(SCHEMA_DIR)
        self.contract_rejected: list[str] = []
        self._n = 0

    def __call__(self, rows: list[dict], scoring: ScoringConfig = SCORING) -> IngestResult:
        self._n += 1
        d = Path(self._tmp.name) / f"run{self._n}"
        (d / "in").mkdir(parents=True)
        (d / "in" / "events.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
        self.contract_rejected = stage_valid_lines(d / "in", d / "staged", self.validator)
        return run_ingest(
            LocalFileEventSource(d / "staged"), self.ledger, self.feedbacks, self.evaluations,
            SQLiteBenchmarkRepository(self.conn), scoring, self.contents,
            on_invocation=lambda p: self.contents.seed(content_record_from_invocation(p)),
        )

    def close(self) -> None:
        self.conn.close()
        self._tmp.cleanup()


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.run = _Run()

    def tearDown(self) -> None:
        self.run.close()


class KeyTest(_Base):
    """キー作成の段（2-a〜2-c）。"""

    def test_2b_separator_in_message_id_is_escaped_and_ingested(self) -> None:
        # trace_id の無い 👎 は product_id/message_id でキーを作る。message_id の / は置き換えて取り込む（D-94）
        inv = _changed(INV[0], **{"identity.message_id": "msg/101"})
        fb = _changed(FB[0], **{"identity.trace_id": None, "identity.message_id": "msg/101"})
        r = self.run([inv, fb])
        self.assertEqual((r.source_rejected, r.linkage_rejected, r.ingested.get("feedback")), (0, [], 1))
        self.assertTrue(self.run.ledger.is_ingested("feedback#product-a/msg%2F101#2026-11-22T01:10:00Z"))


class DedupTest(_Base):
    """重複排除の段（3-a〜3-g）。"""

    def test_3g_scoring_error_is_not_in_ledger_and_retried_after_config_fix(self) -> None:
        # Config に無い QC が入った評価は採点に失敗する。台帳に載せないので、Config を直せば取り込める（F3）
        jr = copy.deepcopy(JR[0])
        jr["qc_results"]["QC-06"] = {"label": "OK", "reason": None}
        r1 = self.run(INV + [jr] + JR[1:])
        self.assertEqual((len(r1.scoring_errors), r1.scored), (1, 3))
        self.assertFalse(self.run.ledger.is_ingested(f"judge_result#{jr['trace_id']}#2026-11-22T01:05:00Z"))
        self.assertEqual(r1.ingested.get("judge_result"), 3)  # 採点に失敗した件は取り込みに数えない

        raw = copy.deepcopy(SCORING_RAW)
        raw["config_version"] = "mock-v1-qc06"
        raw["defaults"]["eligible"]["QC-06"] = True
        raw["defaults"]["weights"]["QC-06"] = 1.0
        r2 = self.run(INV + [jr] + JR[1:], scoring=validate_scoring_config(raw))
        self.assertEqual((r2.scoring_errors, r2.scored, r2.duplicates), ([], 1, 7))
        self.assertIsNotNone(self.run.evaluations.get(jr["trace_id"]))


class LinkTest(_Base):
    """振り分けと紐付けの段（4-a〜4-j）。D-98 の分は test_ingest_linkage.py。"""

    def test_4h_feedback_without_evaluation_is_counted(self) -> None:
        # 回答と 👎 はあるが評価が無い（msg-104 の評価を抜く）。保存はして、件数を出す（F11・D-34）
        r = self.run(INV + FB + JR[:3])
        self.assertEqual((r.ingested.get("feedback"), r.feedback_without_evaluation), (4, 1))

    def test_4h_evaluation_later_in_the_same_run_is_counted_as_linked(self) -> None:
        # 同じ実行で後から来た評価にも結ぶ（評価をすべて保存した後に数える）
        r = self.run(INV + FB + JR)
        self.assertEqual(r.feedback_without_evaluation, 0)


if __name__ == "__main__":
    unittest.main()
