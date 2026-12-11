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
    """G8（docs/notes/contract-vs-models/README.md）: product_id は trace_id の各部分と同じ制約になった。

    正本の回答（2026-12-11）: 制約の違いは意図したものではなく、厳しい方にそろえた。
    product_id も trace_id の各部分も [a-z0-9][a-z0-9-]{0,62}（`.`・`_` 不可、63文字まで）。
    SDK は trace_id を {product_id}_{feature_id}_{ULID}（feature_id が無ければ {product_id}_{ULID}）で
    組み立てるが、スキーマも取り込みも product_id との一致は確かめない。こちらも trace_id の中身は
    解釈せず、一意なキーとして扱う（product_id が要るときは identity.product_id を使う）。
    経緯は docs/notes/contract-vs-models/g8-trace-id-product-id.md に書いている。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.v = ContractValidator(SCHEMA_DIR)
        cls.valid = _by_case("valid")
        cls.invalid = _by_case("invalid")

    def _paths(self, row: dict) -> list[str]:
        return [x.path for x in self.v.validate(row)]

    def test_a_product_id_rejects_what_trace_id_parts_reject(self) -> None:
        # 以前は product_id として通っていた値。feedback の product_id も同じ制約
        for case in (
            "g8-product-id-underscore",
            "g8-product-id-period",
            "g8-product-id-64-chars",
            "g8-feedback-product-id-underscore",
        ):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.invalid[case]), ["identity.product_id"])

    def test_b_trace_id_head_rejects_the_same_values(self) -> None:
        for case in ("g8-trace-id-head-underscore", "g8-trace-id-head-64-chars"):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.invalid[case]), ["identity.trace_id"])

    def test_c_sdk_built_trace_id_passes_at_the_boundaries(self) -> None:
        # 63文字ちょうどの product_id で組んだ trace_id と、feature_id を省いた {product_id}_{ULID}
        for case in ("g8-product-id-63-chars", "g8-trace-id-without-feature-id"):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.valid[case]), [])


if __name__ == "__main__":
    unittest.main()
