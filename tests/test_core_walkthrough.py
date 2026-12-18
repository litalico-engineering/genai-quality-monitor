"""コア機能の通し検証: 契約データ4件を 契約 → 変換（①②③）→ スコア（④⑤）→ DB 格納 まで追う。

入力は data/mock_input/core_walkthrough/ の4件（正常・単一項目の劣化・複数項目の劣化・致命的な劣化）。
1件ごとに llm_invocation・feedback・judge_result（暫定の LLM Judge 結果）がそろっている。
クラスは検証の終了条件にそろえる。説明は docs/notes/core-walkthrough/README.md。

- ContractDataTest   : データが契約スキーマに合い、3種のデータが同じキーで結べる
- ConversionRulesTest: 変換ステップの3段階（①正規化・②算出対象・③重み）
- ScoreFormulaTest   : ④ハードゲートと⑤減点合算 4.0 - 0.5 × Σ w·(4.0 - s)²
- StorageLinkageTest : 集計用 DB（evaluations・feedbacks）とベンチマーク用 DB（benchmark_pool）に、
                       本文（contents）と紐付いたまま入る
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from datetime import date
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
from genai_quality_monitor.core.conversion import (
    decide_eligibility,
    decide_weights,
    normalize,
    resolve_product_config,
)
from genai_quality_monitor.core.judge_result import parse_judge_result
from genai_quality_monitor.core.models import EventType, ScoredJudgement
from genai_quality_monitor.core.scoring import compute_total_score, is_hard_gate, penalty_score, score_one
from genai_quality_monitor.usecases.ingest import content_record_from_invocation, run_ingest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
INPUT_DIR = ROOT / "data" / "mock_input" / "core_walkthrough"
SCORING_CONFIG = ROOT / "config" / "mock" / "scoring.yaml"
QC_IDS = ("QC-01", "QC-02", "QC-03", "QC-04", "QC-05")
TARGET_DATE = date(2026, 11, 22)  # 4件とも JST でこの日

# 期待結果（message_id ごと）。scores は QC-01..05 の順。unclamped は減点合算をそのまま計算した値
# （ハードゲートのときは DB に入る値が None、penalty は試算として式を当てた値）。
EXPECTED = {
    "msg-101": dict(case="normal", scores=(4.0, 4.0, 4.0, 4.0, 4.0), penalty=4.0,
                    adjusted=4.0, flat=4.0, hard_gate=False, unclamped=4.0, rating="thumbs_up"),
    "msg-102": dict(case="single_degradation", scores=(2.0, 4.0, 4.0, 4.0, 4.0), penalty=2.0,
                    adjusted=2.0, flat=2.0, hard_gate=False, unclamped=2.0, rating="thumbs_up"),
    "msg-103": dict(case="multi_degradation", scores=(2.0, 4.0, 4.0, 2.0, 4.0), penalty=0.0,
                    adjusted=0.0, flat=0.0, hard_gate=False, unclamped=0.0, rating="thumbs_down"),
    "msg-104": dict(case="critical_degradation", scores=(4.0, 0.0, 4.0, 4.0, 4.0), penalty=-4.0,
                    adjusted=0.0, flat=0.0, hard_gate=True, unclamped=None, rating="thumbs_down"),
}


def _read_jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (INPUT_DIR / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def _by_message_id(rows: list[dict], *, nested: bool = True) -> dict[str, dict]:
    return {(r["identity"] if nested else r)["message_id"]: r for r in rows}


INVOCATIONS = _by_message_id(_read_jsonl("llm_invocations.jsonl"))
FEEDBACKS = _by_message_id(_read_jsonl("feedbacks.jsonl"))
JUDGES = _by_message_id(_read_jsonl("judge_results.jsonl"), nested=False)


def _scoring():
    return validate_scoring_config(yaml.safe_load(SCORING_CONFIG.read_text(encoding="utf-8")))


class ContractDataTest(unittest.TestCase):
    """終了条件①②: データが契約スキーマに合い、どの段階のデータも同じキーで結べる。"""

    def test_cw01_every_line_conforms_to_its_contract(self) -> None:
        validator = ContractValidator(SCHEMA_DIR)
        for name in ("llm_invocations.jsonl", "feedbacks.jsonl", "judge_results.jsonl"):
            for i, payload in enumerate(_read_jsonl(name), start=1):
                with self.subTest(file=name, line=i):
                    self.assertEqual(list(validator.validate(payload)), [])

    def test_cw02_four_cases_each_have_all_three_events(self) -> None:
        self.assertEqual(set(INVOCATIONS), set(EXPECTED))
        self.assertEqual(set(FEEDBACKS), set(EXPECTED))
        self.assertEqual(set(JUDGES), set(EXPECTED))

    def test_cw03_link_keys_match_across_events(self) -> None:
        for mid in EXPECTED:
            with self.subTest(message_id=mid):
                inv, fb, jr = INVOCATIONS[mid]["identity"], FEEDBACKS[mid]["identity"], JUDGES[mid]
                # llm_invocation と feedback は同じ応答から作られるので identity がそろう
                self.assertEqual(
                    (inv["product_id"], inv["message_id"], inv["trace_id"]),
                    (fb["product_id"], fb["message_id"], fb["trace_id"]),
                )
                # judge_result は trace_id で llm_invocation に、(product_id, message_id) で feedback に結ぶ
                self.assertEqual((jr["product_id"], jr["message_id"], jr["trace_id"]),
                                 (inv["product_id"], inv["message_id"], inv["trace_id"]))


class ConversionRulesTest(unittest.TestCase):
    """終了条件③: 変換ステップの3段階（config/mock/scoring.yaml の値で動かす）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.config = resolve_product_config(_scoring(), "product-a")

    def test_cw10_rule1_normalize_maps_labels_to_scores(self) -> None:
        # ① OK → 4.0 / warning → 2.0 / critical → 0.0
        self.assertEqual(dict(self.config.normalization), {"OK": 4.0, "warning": 2.0, "critical": 0.0})
        for mid, exp in EXPECTED.items():
            with self.subTest(message_id=mid, case=exp["case"]):
                scores = normalize(parse_judge_result(JUDGES[mid]), self.config)
                self.assertEqual(tuple(scores[qc] for qc in QC_IDS), exp["scores"])

    def test_cw11_rule2_all_qcs_are_eligible(self) -> None:
        # ② product-a に上書きは無いので、既定どおり5つとも算出対象
        self.assertEqual(dict(decide_eligibility(self.config)), {qc: True for qc in QC_IDS})

    def test_cw12_rule3_all_weights_are_one(self) -> None:
        # ③ 重みはすべて 1.0（調整後スコアとフラットスコアが同じ値になる）
        self.assertEqual(dict(decide_weights(self.config)), {qc: 1.0 for qc in QC_IDS})


class ScoreFormulaTest(unittest.TestCase):
    """終了条件④: ④ハードゲート → ⑤減点合算 4.0 - 0.5 × Σ w·(4.0 - s)²。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.config = resolve_product_config(_scoring(), "product-a")
        cls.eligible = {qc: True for qc in QC_IDS}
        cls.weights = {qc: 1.0 for qc in QC_IDS}

    def _scores(self, mid: str) -> dict[str, float]:
        return dict(zip(QC_IDS, EXPECTED[mid]["scores"]))

    def test_cw20_hard_gate_fires_only_on_critical(self) -> None:
        for mid, exp in EXPECTED.items():
            with self.subTest(message_id=mid, case=exp["case"]):
                self.assertIs(is_hard_gate(self._scores(mid), self.eligible), exp["hard_gate"])

    def test_cw21_penalty_formula_values(self) -> None:
        # 正常 0 点減点 / 単一 0.5×2²=2 / 複数 0.5×(2²+2²)=4 / 致命 0.5×4²=8（試算で -4.0）
        for mid, exp in EXPECTED.items():
            with self.subTest(message_id=mid, case=exp["case"]):
                self.assertEqual(penalty_score(self._scores(mid), self.eligible, self.weights), exp["penalty"])

    def test_cw22_total_score(self) -> None:
        for mid, exp in EXPECTED.items():
            with self.subTest(message_id=mid, case=exp["case"]):
                r = compute_total_score(self._scores(mid), self.eligible, self.weights)
                self.assertEqual((r.adjusted_score, r.flat_score, r.hard_gate_triggered),
                                 (exp["adjusted"], exp["flat"], exp["hard_gate"]))
                self.assertEqual(r.adjusted_score_unclamped, exp["unclamped"])
                self.assertEqual(r.flat_score_unclamped, exp["unclamped"])

    def test_cw23_multi_degradation_and_critical_differ_only_by_gate(self) -> None:
        # どちらも 0.0 点だが、ハードゲートかどうかと unclamped で区別できる
        multi = compute_total_score(self._scores("msg-103"), self.eligible, self.weights)
        crit = compute_total_score(self._scores("msg-104"), self.eligible, self.weights)
        self.assertEqual(multi.adjusted_score, crit.adjusted_score)
        self.assertNotEqual((multi.hard_gate_triggered, multi.adjusted_score_unclamped),
                            (crit.hard_gate_triggered, crit.adjusted_score_unclamped))

    def test_cw24_score_one_runs_the_same_steps(self) -> None:
        # 1件の入口 score_one が ①〜⑤ を通して同じ結果を出す
        for mid, exp in EXPECTED.items():
            with self.subTest(message_id=mid, case=exp["case"]):
                out = score_one(parse_judge_result(JUDGES[mid]), self.config)
                self.assertIsInstance(out, ScoredJudgement)
                self.assertEqual((out.result.adjusted_score, out.result.hard_gate_triggered),
                                 (exp["adjusted"], exp["hard_gate"]))


# 本文（contents）・評価（evaluations）・ベンチマーク基準値（benchmark_pool）を trace_id で、
# 人間評価（feedbacks）を (product_id, message_id) で結ぶ。どこかで紐付けが切れていれば行が欠ける。
LINKAGE_SQL = """
SELECT
  c.trace_id, c.product_id, c.message_id, c.model_id AS c_model_id, c.prompt_version AS c_prompt_version,
  e.message_id AS e_message_id, e.model_id AS e_model_id, e.prompt_version AS e_prompt_version,
  e.config_version, e.judge_model_id, e.judge_prompt_version, e.target_date_jst,
  e.qc_raw_labels, e.qc_scores, e.adjusted_score, e.flat_score, e.hard_gate_triggered,
  e.adjusted_score_unclamped, e.flat_score_unclamped,
  p.message_id AS p_message_id, p.product_id AS p_product_id, p.model_id AS p_model_id,
  p.prompt_version AS p_prompt_version, p.config_version AS p_config_version,
  p.base_adjusted_score, p.base_flat_score, p.base_qc_scores,
  f.trace_id AS f_trace_id, f.rating, f.comment
FROM contents c
JOIN evaluations e ON e.trace_id = c.trace_id
JOIN benchmark_pool p ON p.trace_id = e.trace_id
JOIN feedbacks f ON f.product_id = e.product_id AND f.message_id = e.message_id
ORDER BY c.message_id
"""


class StorageLinkageTest(unittest.TestCase):
    """終了条件⑤: 集計用 DB とベンチマーク用 DB に、すべてのデータが紐付いたまま入る。

    本番の順（契約検証 → 取り込み → スコア算出 → 保存）で一時 SQLite に流し、SQL で結んで確かめる。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        work = Path(cls._tmp.name)
        cls.scoring = _scoring()
        cls.conn = connect(work / "walkthrough.sqlite3")
        contents = SQLiteContentStore(cls.conn)
        cls.feedback_repo = SQLiteFeedbackRepository(cls.conn)
        cls.rejected = stage_valid_lines(INPUT_DIR, work / "staged", ContractValidator(SCHEMA_DIR))
        cls.result = run_ingest(
            LocalFileEventSource(work / "staged"), SQLiteIngestLedger(cls.conn), cls.feedback_repo,
            SQLiteEvaluationRepository(cls.conn), SQLiteBenchmarkRepository(cls.conn), cls.scoring, contents,
            on_invocation=lambda p: contents.seed(content_record_from_invocation(p)),
        )
        cls.conn.row_factory = sqlite3.Row
        cls.rows = {r["message_id"]: r for r in cls.conn.execute(LINKAGE_SQL)}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.conn.close()
        cls._tmp.cleanup()

    def test_cw30_every_event_is_ingested_and_scored(self) -> None:
        self.assertEqual(self.rejected, [])
        self.assertEqual(self.result.ingested, {EventType.LLM_INVOCATION: 4, EventType.FEEDBACK: 4,
                                                EventType.JUDGE_RESULT: 4})
        self.assertEqual((self.result.scored, self.result.duplicates, self.result.scoring_errors), (4, 0, []))

    def test_cw31_each_table_has_four_rows(self) -> None:
        for table in ("contents", "evaluations", "feedbacks", "benchmark_pool"):
            with self.subTest(table=table):
                self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 4)

    def test_cw32_all_four_join_without_loss(self) -> None:
        # 4表を結んでも1件も欠けず、増えもしない（1応答 = 1行）
        self.assertEqual(sorted(self.rows), sorted(EXPECTED))

    def test_cw33_keys_and_versions_stay_linked(self) -> None:
        for mid in EXPECTED:
            with self.subTest(message_id=mid):
                r, inv, jr = self.rows[mid], INVOCATIONS[mid], JUDGES[mid]
                self.assertEqual(r["trace_id"], inv["identity"]["trace_id"])
                self.assertEqual(r["f_trace_id"], FEEDBACKS[mid]["identity"]["trace_id"])
                self.assertEqual({r["message_id"], r["e_message_id"], r["p_message_id"]}, {mid})
                self.assertEqual(r["p_product_id"], "product-a")
                # 回答側の版は llm_invocation の model から、3表に同じ値で入る
                model = (inv["model"]["model_id"], inv["model"]["prompt_version"])
                for prefix in ("c", "e", "p"):
                    self.assertEqual((r[f"{prefix}_model_id"], r[f"{prefix}_prompt_version"]), model)
                # 評価側の版は judge_result と scoring.yaml から
                self.assertEqual((r["judge_model_id"], r["judge_prompt_version"]),
                                 (jr["judge"]["model_id"], jr["judge"]["prompt_version"]))
                self.assertEqual({r["config_version"], r["p_config_version"]}, {self.scoring.config_version})
                self.assertEqual(r["target_date_jst"], TARGET_DATE.isoformat())

    def test_cw34_scores_are_stored_as_expected(self) -> None:
        for mid, exp in EXPECTED.items():
            with self.subTest(message_id=mid, case=exp["case"]):
                r = self.rows[mid]
                labels = {qc: v["label"] for qc, v in JUDGES[mid]["qc_results"].items()}
                self.assertEqual(json.loads(r["qc_raw_labels"]), labels)
                self.assertEqual(json.loads(r["qc_scores"]), dict(zip(QC_IDS, exp["scores"])))
                self.assertEqual((r["adjusted_score"], r["flat_score"], bool(r["hard_gate_triggered"])),
                                 (exp["adjusted"], exp["flat"], exp["hard_gate"]))
                self.assertEqual((r["adjusted_score_unclamped"], r["flat_score_unclamped"]),
                                 (exp["unclamped"], exp["unclamped"]))
                self.assertEqual(r["rating"], exp["rating"])

    def test_cw35_benchmark_pool_keeps_the_same_scores(self) -> None:
        # 回帰の基準値は評価と同じ値（後で新しい Judge・Config の結果と比べる元になる）
        for mid in EXPECTED:
            with self.subTest(message_id=mid):
                r = self.rows[mid]
                self.assertEqual((r["base_adjusted_score"], r["base_flat_score"]),
                                 (r["adjusted_score"], r["flat_score"]))
                self.assertEqual(json.loads(r["base_qc_scores"]), json.loads(r["qc_scores"]))

    def test_cw36_repository_join_attaches_exactly_its_own_feedback(self) -> None:
        joined = self.feedback_repo.list_evaluations_with_feedback(TARGET_DATE, TARGET_DATE, "product-a")
        self.assertEqual(len(joined), 4)
        for item in joined:
            with self.subTest(message_id=item.evaluation.message_id):
                self.assertEqual(len(item.feedbacks), 1)
                fb = item.feedbacks[0]
                self.assertEqual((fb.product_id, fb.message_id, fb.trace_id),
                                 (item.evaluation.product_id, item.evaluation.message_id, item.evaluation.trace_id))


if __name__ == "__main__":
    unittest.main()
