"""契約検証の例外ケース（docs/notes/ingest-exceptions の 1-a〜1-h）を、契約データ4件を変えて確かめる。

入力は data/mock_input/core_walkthrough/ の4件。各ケースは、その行を1か所だけ変えたものを一時フォルダに書き、
mock_smoke と同じ順（stage_valid_lines → LocalFileEventSource）で流す。1件の誤りで全体を止めず、
その行だけを落として理由を残すこと（D-28・D-85）を確かめる。
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from genai_quality_monitor.adapters.contract_validator import ContractValidator, stage_valid_lines
from genai_quality_monitor.adapters.mock import LocalFileEventSource

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schemas"
INPUT_DIR = ROOT / "data" / "mock_input" / "core_walkthrough"


def _rows(name: str) -> list[dict]:
    return [json.loads(x) for x in (INPUT_DIR / name).read_text(encoding="utf-8").splitlines() if x.strip()]


FB = _rows("feedbacks.jsonl")


def _line(row: dict) -> bytes:
    return json.dumps(row, ensure_ascii=False).encode("utf-8")


class ContractExceptionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = ContractValidator(SCHEMA_DIR)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _stage(self, lines: list[bytes]) -> tuple[list[str], list[dict]]:
        """feedbacks.jsonl に lines を書いて契約検証し、(落とした記録, 通った行) を返す。"""
        (self.dir / "in").mkdir()
        (self.dir / "in" / "feedbacks.jsonl").write_bytes(b"\n".join(lines) + b"\n")
        rejected = stage_valid_lines(self.dir / "in", self.dir / "staged", self.validator)
        # splitlines() は U+2028 でも割るので、改行だけで区切る（1-e）
        text = (self.dir / "staged" / "feedbacks.jsonl").read_text("utf-8")
        kept = [json.loads(x) for x in text.split("\n") if x]
        return rejected, kept

    def test_1b_undecodable_line_is_rejected_alone(self) -> None:
        # 2行目だけ UTF-8 として読めないバイトを入れる。全体は止まらず、その行だけが落ちる
        broken = _line(FB[1]).replace(b"thumbs_up", b"thumbs_\xffup")
        rejected, kept = self._stage([_line(FB[0]), broken, _line(FB[2]), _line(FB[3])])
        self.assertEqual(rejected, ["feedbacks.jsonl:2 (root) UTF-8 として読めません"])
        self.assertEqual([r["identity"]["message_id"] for r in kept], ["msg-101", "msg-103", "msg-104"])

    def test_1b_event_source_also_rejects_the_line_alone(self) -> None:
        # 契約検証を通さずに読んでも、読み込み全体は止まらない
        (self.dir / "feedbacks.jsonl").write_bytes(b"\xff\n" + _line(FB[0]) + b"\n")
        source = LocalFileEventSource(self.dir)
        events = list(source.read())
        self.assertEqual([e.source for e in events], ["feedbacks.jsonl:2"])
        self.assertEqual([(r.source, r.reason) for r in source.rejected], [("feedbacks.jsonl:1", "UTF-8 として読めません")])

    def test_1e_line_separator_inside_a_string_does_not_split_the_line(self) -> None:
        # comment に U+2028・U+2029・NEL を入れても1行のまま。区切りは改行だけ（JSON Lines）
        row = copy.deepcopy(FB[2])
        row["feedback"]["comment"] = "変え方が 分からなかった \x85"
        rejected, kept = self._stage([_line(row)])
        self.assertEqual(rejected, [])
        self.assertEqual(kept[0]["feedback"]["comment"], "変え方が 分からなかった \x85")

    def test_1e_event_source_reads_the_same_line_count(self) -> None:
        row = copy.deepcopy(FB[2])
        row["feedback"]["comment"] = "a b"
        rejected, _ = self._stage([_line(row), _line(FB[3])])
        self.assertEqual(rejected, [])
        events = list(LocalFileEventSource(self.dir / "staged").read())
        self.assertEqual([e.source for e in events], ["feedbacks.jsonl:1", "feedbacks.jsonl:2"])

    def test_1g_non_string_event_type_is_a_violation_not_a_crash(self) -> None:
        for value in ([], {}, ["feedback"]):
            with self.subTest(event_type=value):
                row = copy.deepcopy(FB[0])
                row["event_type"] = value
                violations = self.validator.validate(row)
                # 知らない種別と同じく event-v1 にかかり、どの枝にも当てはまらない違反になる
                self.assertEqual([v.path for v in violations], [""])

    def test_1g_other_lines_are_still_kept(self) -> None:
        row = copy.deepcopy(FB[0])
        row["event_type"] = []
        rejected, kept = self._stage([_line(row), _line(FB[1])])
        self.assertEqual(len(rejected), 1)
        self.assertTrue(rejected[0].startswith("feedbacks.jsonl:1 (root) "))
        self.assertEqual([r["identity"]["message_id"] for r in kept], ["msg-102"])


if __name__ == "__main__":
    unittest.main()
