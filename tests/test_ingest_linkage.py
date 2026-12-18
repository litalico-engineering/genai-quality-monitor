"""取り込みの紐付けの確認（D-98）を、契約データ4件（data/mock_input/core_walkthrough/）を1か所だけ変えて確かめる。

trace_id は中身を解釈しない一意なキー。結ぶ相手は、この実行の llm_invocation と ContentStore（前の実行の分）。
結べない・食い違う行は落として linkage_rejected に理由を残す。何度確かめても結果が変わらないものは
台帳に載せ（次の実行では重複になる）、回答がまだ届いていないだけかもしれないものは載せない。
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

import yaml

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
from genai_quality_monitor.usecases.ingest import IngestResult, content_record_from_invocation, run_ingest

ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "data" / "mock_input" / "core_walkthrough"
SCORING = validate_scoring_config(
    yaml.safe_load((ROOT / "config" / "mock" / "scoring.yaml").read_text(encoding="utf-8")))


def _rows(name: str) -> list[dict]:
    return [json.loads(x) for x in (INPUT_DIR / name).read_text(encoding="utf-8").splitlines() if x.strip()]


INV, FB, JR = _rows("llm_invocations.jsonl"), _rows("feedbacks.jsonl"), _rows("judge_results.jsonl")


class _Run:
    """1つの DB に対して、渡した行で run_ingest を何度でも動かす。"""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = connect()
        self.contents = SQLiteContentStore(self.conn)
        self.ledger = SQLiteIngestLedger(self.conn)
        self.feedbacks = SQLiteFeedbackRepository(self.conn)
        self.evaluations = SQLiteEvaluationRepository(self.conn)
        self._n = 0

    def __call__(self, rows: list[dict]) -> IngestResult:
        self._n += 1
        d = Path(self._tmp.name) / f"run{self._n}"
        d.mkdir()
        (d / "events.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
        return run_ingest(
            LocalFileEventSource(d), self.ledger, self.feedbacks, self.evaluations,
            SQLiteBenchmarkRepository(self.conn), SCORING, self.contents,
            on_invocation=lambda p: self.contents.seed(content_record_from_invocation(p)),
        )

    def close(self) -> None:
        self.conn.close()
        self._tmp.cleanup()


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


class LinkageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.run = _Run()

    def tearDown(self) -> None:
        self.run.close()

    def _reasons(self, r: IngestResult) -> list[str]:
        return [x.split(" ", 1)[1] for x in r.linkage_rejected]

    def test_l01_four_cases_link_without_rejection(self) -> None:
        r = self.run(INV + FB + JR)
        self.assertEqual(r.linkage_rejected, [])
        self.assertEqual(r.scored, 4)

    def test_l02_judge_without_answer_is_rejected_and_retried_later(self) -> None:
        # 回答が届く前に Judge だけ取り込んだとき。台帳に載せないので、回答が届いた後の実行で取り込める
        r1 = self.run(JR[:1])
        self.assertEqual(self._reasons(r1), [f"結べる llm_invocation がありません（trace_id: {JR[0]['trace_id']}）"])
        self.assertEqual(r1.scored, 0)
        r2 = self.run(INV[:1] + JR[:1])
        self.assertEqual((r2.linkage_rejected, r2.duplicates, r2.scored), ([], 0, 1))

    def test_l03_answer_from_previous_run_is_linked(self) -> None:
        # 回答を前の実行で取り込み済みでも、ContentStore から引いて回答日時・モデルで結ぶ
        self.run(INV)
        r = self.run(INV + JR)
        self.assertEqual((r.duplicates, r.scored), (4, 4))
        rec = self.run.evaluations.get(JR[0]["trace_id"])
        self.assertEqual((rec.evaluated_at_utc.isoformat(), rec.model_id), ("2026-11-22T01:00:00+00:00", "answer-model-v1"))

    def test_l04_second_invocation_with_other_timestamp_is_rejected_for_good(self) -> None:
        # SDK の不具合で trace_id が使い回された想定。先着を正とし、2件目は台帳に載せて繰り返さない
        second = _changed(INV[0], timestamp="2026-11-22T20:00:00Z", **{"model.model_id": "answer-model-v2"})
        r = self.run(INV + [second])
        self.assertEqual(self._reasons(r), [
            f"同じ trace_id の llm_invocation が先に届いています（trace_id: {INV[0]['identity']['trace_id']}）"])
        self.assertEqual(self.run.contents.get(INV[0]["identity"]["trace_id"]).model_id, "answer-model-v1")
        self.assertEqual(self.run([second]).duplicates, 1)

    def test_l05_second_judge_is_rejected_for_good(self) -> None:
        again = _changed(JR[0], evaluated_at="2026-11-23T01:05:00Z", **{"qc_results.QC-01.label": "critical"})
        r = self.run(INV + JR + [again])
        self.assertEqual(self._reasons(r), [
            f"同じ trace_id の judge_result が先に届いています（trace_id: {JR[0]['trace_id']}）"])
        self.assertEqual(r.scored, 4)
        self.assertEqual(self.run.evaluations.get(JR[0]["trace_id"]).adjusted_score, 4.0)  # 先着が残る
        self.assertEqual(self.run([again]).duplicates, 1)

    def test_l06_ids_must_match_the_answer(self) -> None:
        trace_id = JR[0]["trace_id"]
        for label, row, name, theirs, mine in (
            ("judge product_id", _changed(JR[0], product_id="product-b"), "product_id", "product-a", "product-b"),
            ("judge message_id", _changed(JR[0], message_id="msg-999"), "message_id", "msg-101", "msg-999"),
            ("feedback product_id", _changed(FB[0], **{"identity.product_id": "product-b"}),
             "product_id", "product-a", "product-b"),
            ("feedback message_id", _changed(FB[0], **{"identity.message_id": "msg-999"}),
             "message_id", "msg-101", "msg-999"),
        ):
            with self.subTest(label):
                run = _Run()
                try:
                    r = run(INV + [row])
                    self.assertEqual(self._reasons(r), [
                        f"{name} が llm_invocation と違います（trace_id: {trace_id}, llm_invocation: {theirs}, この行: {mine}）"])
                    self.assertEqual(run([row]).duplicates, 1)  # 台帳に載る
                finally:
                    run.close()

    def test_l07_feedback_without_answer_is_rejected_and_retried_later(self) -> None:
        r1 = self.run(FB[:1])
        self.assertEqual(self._reasons(r1), [
            f"結べる llm_invocation がありません（trace_id: {FB[0]['identity']['trace_id']}）"])
        r2 = self.run(INV[:1] + FB[:1])
        self.assertEqual((r2.linkage_rejected, r2.ingested.get("feedback")), ([], 1))

    def test_l08_feedback_on_another_day_is_rejected_for_good(self) -> None:
        # 回答は 2026-11-22 01:00Z（JST 11/22 10:00）。JST の日付で比べる
        for ts, ok in (("2026-11-22T14:59:59Z", True),    # JST 11/22 23:59:59
                       ("2026-11-22T15:00:00Z", False)):  # JST 11/23 00:00:00
            with self.subTest(ts=ts):
                run = _Run()
                try:
                    row = _changed(FB[0], timestamp=ts)
                    r = run(INV[:1] + [row])
                    if ok:
                        self.assertEqual(r.linkage_rejected, [])
                    else:
                        self.assertEqual([x.split(" ", 1)[1] for x in r.linkage_rejected], [
                            "回答の日と違う日の feedback です（回答: 2026-11-22, feedback: 2026-11-23, "
                            f"trace_id: {INV[0]['identity']['trace_id']}）"])
                        self.assertEqual(run([row]).duplicates, 1)
                finally:
                    run.close()

    def test_l09_feedback_without_trace_id_links_by_message_id(self) -> None:
        no_trace = _changed(FB[0], **{"identity.trace_id": None})
        r = self.run(INV[:1] + [no_trace])
        self.assertEqual((r.linkage_rejected, r.ingested.get("feedback")), ([], 1))
        # 前の実行の回答とも結ぶ。同じ日でなければ落とす
        late = _changed(FB[1], timestamp="2026-11-23T02:10:00Z", **{"identity.trace_id": None})
        self.run(INV[1:2])
        r2 = self.run([late])
        self.assertEqual(len(r2.linkage_rejected), 1)
        self.assertIn("回答の日と違う日の feedback です", r2.linkage_rejected[0])

    def test_l10_feedback_without_trace_id_and_no_answer_is_rejected(self) -> None:
        no_trace = _changed(FB[0], **{"identity.trace_id": None, "identity.message_id": "msg-999"})
        r = self.run(INV[:1] + [no_trace])
        self.assertEqual(self._reasons(r), [
            "結べる llm_invocation がありません（product_id: product-a, message_id: msg-999）"])


if __name__ == "__main__":
    unittest.main()
