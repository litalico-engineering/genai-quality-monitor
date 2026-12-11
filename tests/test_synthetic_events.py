"""合成 JSONL（data/mock_input/synthetic/）の正常・違反・重複が、期待どおりに判定されるかを確かめる。

各行の custom.case にケース名を、違反の行は custom.expected_path に期待する違反の path を書いている。
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from genai_quality_monitor.adapters.contract_validator import ContractValidator
from genai_quality_monitor.core.idempotency import compute_idempotency_key

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
SYNTHETIC_DIR = ROOT / "data" / "mock_input" / "synthetic"


def _rows(name: str) -> list[dict]:
    path = SYNTHETIC_DIR / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _by_case(name: str) -> dict[str, dict]:
    return {r["custom"]["case"]: r for r in _rows(name)}


def _key(row: dict) -> str:
    return compute_idempotency_key(row["event_type"], row)


class SyntheticEventsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.v = ContractValidator(SCHEMA_DIR)

    def _paths(self, row: dict) -> list[str]:
        return [x.path for x in self.v.validate(row)]

    def test_valid_rows_have_no_violations(self) -> None:
        for row in _rows("valid"):
            with self.subTest(case=row["custom"]["case"]):
                self.assertEqual(self._paths(row), [])

    def test_invalid_rows_have_exactly_the_expected_violation(self) -> None:
        for row in _rows("invalid"):
            with self.subTest(case=row["custom"]["case"]):
                self.assertEqual(self._paths(row), [row["custom"]["expected_path"]])

    def test_duplicate_pairs_share_an_idempotency_key(self) -> None:
        rows = _by_case("duplicate")
        for first, second in (
            ("dup-llm-first", "dup-llm-second-same-instant-jst"),  # +09:00 でも UTC にそろえて同じキー
            ("dup-feedback-first", "dup-feedback-second"),  # trace_id が無い: product_id/message_id で判定
        ):
            with self.subTest(pair=first):
                self.assertEqual(self._paths(rows[first]), [])
                self.assertEqual(self._paths(rows[second]), [])
                self.assertEqual(_key(rows[first]), _key(rows[second]))


class G8ProductIdInTraceIdTest(unittest.TestCase):
    """G8（docs/notes/contract-vs-models/README.md）: 部品は単体で通るのに、要件どおり組むと落ちる。

    要件は trace_id を {product_id}_{use_case}_{ULID} とするが、trace_id の先頭は
    [a-z0-9][a-z0-9-]{0,62} で、product_id が使える `.`・`_` を許さない。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.v = ContractValidator(SCHEMA_DIR)
        cls.valid = _by_case("valid")
        cls.invalid = _by_case("invalid")

    def _paths(self, row: dict) -> list[str]:
        return [x.path for x in self.v.validate(row)]

    def test_a_product_id_with_underscore_is_valid_alone(self) -> None:
        # product_id と trace_id の対応はスキーマが見ていないので、別プロダクトの trace_id でも通る
        self.assertEqual(self._paths(self.valid["g8-part-a-product-id-alone"]), [])

    def test_b_use_case_and_ulid_part_is_valid_alone(self) -> None:
        self.assertEqual(self._paths(self.valid["g8-part-b-trace-id-alone"]), [])

    def test_c_feedback_accepts_the_same_pair(self) -> None:
        # feedback の trace_id には形のチェックが無い
        self.assertEqual(self._paths(self.valid["g8-part-c-feedback-same-pair"]), [])

    def test_d_combined_llm_trace_id_is_rejected_today(self) -> None:
        row = self.invalid["g8-product-id-with-underscore-in-trace-id"]
        self.assertEqual(self._paths(row), ["identity.trace_id"])

    # G8: 正本の回答待ち。要件どおりなら違反0のはずだが、今の契約では identity.trace_id で落ちる。
    # 正本が直れば unexpected success になるので、そのときにこの印と test_d を見直す
    @unittest.expectedFailure
    def test_e_combined_llm_trace_id_should_be_valid_per_requirement(self) -> None:
        row = self.invalid["g8-product-id-with-underscore-in-trace-id"]
        self.assertEqual(self._paths(row), [])


if __name__ == "__main__":
    unittest.main()
