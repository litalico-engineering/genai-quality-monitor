from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from genai_quality_monitor.adapters.contract_validator import ContractValidator
from genai_quality_monitor.cli.validate_events import run

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
WALKTHROUGH_DIR = ROOT / "data" / "mock_input" / "core_walkthrough"
EXAMPLES_DIR = SCHEMA_DIR / "examples"

FEEDBACK = {
    "schema_version": "1.0",
    "event_type": "feedback",
    "timestamp": "2026-11-22T17:00:00Z",
    "identity": {"product_id": "product-a", "message_id": "msg-002"},
    "feedback": {"rating": "thumbs_down"},
}
LLM = {
    "schema_version": "1.0",
    "event_type": "llm_invocation",
    "timestamp": "2026-11-22T01:00:00Z",
    "identity": {"product_id": "product-a", "trace_id": "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B"},
    "model": {"model_id": "answer-model-v1"},
    "usage": {"input_tokens": 1, "output_tokens": 1},
}
JUDGE = {
    "schema_version": "0.1",
    "event_type": "judge_result",
    "trace_id": "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B",
    "product_id": "product-a",
    "message_id": "msg-001",
    "evaluated_at": "2026-11-22T01:05:00Z",
    "output_format": "ternary",
    "judge": {"model_id": "judge-model-v1", "prompt_version": "j1"},
    "qc_results": {"QC-01": {"label": "OK", "reason": None}},
}


def _paths(validator: ContractValidator, payload: object) -> list[str]:
    return [v.path for v in validator.validate(payload)]


class ContractValidatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.v = ContractValidator(SCHEMA_DIR)

    def test_valid_events_have_no_violations(self) -> None:
        for payload in (FEEDBACK, LLM, JUDGE):
            with self.subTest(event_type=payload["event_type"]):
                self.assertEqual(self.v.validate(payload), [])

    def test_walkthrough_data_has_no_violations(self) -> None:
        out = io.StringIO()
        self.assertEqual(run([WALKTHROUGH_DIR], SCHEMA_DIR, out), 0, out.getvalue())

    def test_feedback_rating_outside_enum(self) -> None:
        bad = copy.deepcopy(FEEDBACK)
        bad["feedback"]["rating"] = "good"
        self.assertEqual(_paths(self.v, bad), ["feedback.rating"])

    def test_timestamp_must_be_date_time(self) -> None:
        bad = copy.deepcopy(FEEDBACK)
        bad["timestamp"] = "2026-11-22 17:00"
        self.assertEqual(_paths(self.v, bad), ["timestamp"])

    def test_llm_trace_id_pattern(self) -> None:
        bad = copy.deepcopy(LLM)
        bad["identity"]["trace_id"] = "abc"
        self.assertEqual(_paths(self.v, bad), ["identity.trace_id"])

    def test_judge_trace_id_uses_contract_pattern(self) -> None:
        bad = copy.deepcopy(JUDGE)
        bad["trace_id"] = "abc"
        self.assertEqual(_paths(self.v, bad), ["trace_id"])

    def test_judge_version_is_nested(self) -> None:
        # G3: Judge の版は入れ子の judge.model_id・judge.prompt_version で持つ
        bad = copy.deepcopy(JUDGE)
        del bad["judge"]
        bad["judge_model_id"] = "judge-model-v1"
        bad["judge_prompt_version"] = "j1"
        self.assertEqual(_paths(self.v, bad), [""])

    def test_judge_label_must_match_output_format(self) -> None:
        ternary_with_int = copy.deepcopy(JUDGE)
        ternary_with_int["qc_results"]["QC-01"]["label"] = 5
        five_with_str = copy.deepcopy(JUDGE)
        five_with_str["output_format"] = "five_level"
        for bad in (ternary_with_int, five_with_str):
            with self.subTest(output_format=bad["output_format"]):
                self.assertEqual(_paths(self.v, bad), ["qc_results.QC-01.label"])

    def test_judge_qc_results_must_not_be_empty(self) -> None:
        bad = copy.deepcopy(JUDGE)
        bad["qc_results"] = {}
        self.assertEqual(_paths(self.v, bad), ["qc_results"])

    def test_unknown_event_type_is_rejected(self) -> None:
        self.assertEqual(_paths(self.v, {"event_type": "mystery"}), [""])

    def test_contract_valid_examples_have_no_violations(self) -> None:
        # 正本の CI が「通る」と保証している例。こちらの Registry の組み方と
        # event_type での振り分けが、正本と同じ判定をするかを確かめる
        paths = sorted((EXAMPLES_DIR / "valid").glob("*.json"))
        self.assertEqual(len(paths), 15)
        for path in paths:
            with self.subTest(example=path.name):
                self.assertEqual(self.v.validate(json.loads(path.read_text(encoding="utf-8"))), [])

    def test_contract_invalid_examples_have_violations(self) -> None:
        paths = sorted((EXAMPLES_DIR / "invalid").glob("*.json"))
        self.assertEqual(len(paths), 32)
        for path in paths:
            with self.subTest(example=path.name):
                self.assertNotEqual(self.v.validate(json.loads(path.read_text(encoding="utf-8"))), [])

    def test_local_schema_says_it_is_not_the_contract(self) -> None:
        schema = json.loads((SCHEMA_DIR / "local" / "judge-result-v0.schema.json").read_text())
        self.assertIn("正本ではない", schema["description"])


class ValidateEventsCliTest(unittest.TestCase):
    def test_writes_one_line_per_violation_and_exits_1(self) -> None:
        bad = copy.deepcopy(FEEDBACK)
        bad["feedback"]["rating"] = "good"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.jsonl"
            path.write_text(json.dumps(bad) + "\n\nnot json\n", encoding="utf-8")
            out = io.StringIO()
            code = run([path], SCHEMA_DIR, out)
        lines = out.getvalue().splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].endswith("x.jsonl:1\tfeedback.rating\t'good' is not one of ['thumbs_up', 'thumbs_down']"))
        self.assertIn("x.jsonl:3\t(root)\tJSON として読めません", lines[1])
        self.assertEqual(lines[2], "違反 2 件")


if __name__ == "__main__":
    unittest.main()
