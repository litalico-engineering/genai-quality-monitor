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


if __name__ == "__main__":
    unittest.main()
