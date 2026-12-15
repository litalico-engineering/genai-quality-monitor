"""契約検証の例外ケース（docs/notes/ingest-exceptions の 1-a〜1-h）を、契約データ4件を変えて確かめる。

入力は data/mock_input/core_walkthrough/ の4件。各ケースは、その行を1か所だけ変えたものを一時フォルダに書き、
契約検証を通してから読み込む順（stage_valid_lines → LocalFileEventSource）で流す。1件の誤りで全体を止めず、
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


def _without(row: dict, key: str) -> dict:
    return {k: v for k, v in row.items() if k != key}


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

    def _fresh(self) -> None:
        """subTest ごとに一時フォルダを作り直す。"""
        self.tearDown()
        self.setUp()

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


    def test_1a_files_not_for_ingest_are_not_read(self) -> None:
        # benchmark_ で始まるファイル・拡張子が .jsonl でないファイル・サブフォルダは読まない
        (self.dir / "in" / "sub").mkdir(parents=True)
        for name in ("benchmark_feedbacks.jsonl", "feedbacks.json", "sub/feedbacks.jsonl"):
            (self.dir / "in" / name).write_bytes(_line(FB[0]) + b"\n")
        rejected = stage_valid_lines(self.dir / "in", self.dir / "staged", self.validator)
        self.assertEqual(rejected, [])
        self.assertEqual(sorted(p.name for p in (self.dir / "staged").iterdir()), [])

    def test_1c_blank_lines_are_skipped(self) -> None:
        rejected, kept = self._stage([b"", _line(FB[0]), b"   ", b"\t", _line(FB[1])])
        self.assertEqual(rejected, [])
        self.assertEqual(len(kept), 2)

    def test_1d_unreadable_json_is_rejected_alone(self) -> None:
        for label, broken in (("閉じ括弧が無い", _line(FB[1])[:-1]),
                              ("BOM 付き", b"\xef\xbb\xbf" + _line(FB[1]))):
            with self.subTest(label):
                self._fresh()
                rejected, kept = self._stage([_line(FB[0]), broken])
                self.assertEqual(len(rejected), 1)
                self.assertTrue(rejected[0].startswith("feedbacks.jsonl:2 (root) "))
                self.assertEqual([r["identity"]["message_id"] for r in kept], ["msg-101"])

    def test_1f_unresolvable_event_type_is_an_event_v1_violation(self) -> None:
        rows = {"オブジェクトでない": [1, 2], "event_type が無い": _without(FB[0], "event_type"),
                "知らない種別": {**FB[0], "event_type": "unknown"}, "数": {**FB[0], "event_type": 1}}
        for label, row in rows.items():
            with self.subTest(label):
                self.assertEqual([v.path for v in self.validator.validate(row)], [""])

    def test_1h_schema_violations_are_all_recorded_and_the_line_dropped(self) -> None:
        cases = {
            "必須の欠け": (_without(FB[0], "timestamp"), [""]),
            "列挙の外": ({**FB[0], "feedback": {**FB[0]["feedback"], "rating": "good"}}, ["feedback.rating"]),
            "const": ({**FB[0], "schema_version": "2.0"}, ["schema_version"]),
            "日時の形（タイムゾーン無し）": ({**FB[0], "timestamp": "2026-11-22T01:10:00"}, ["timestamp"]),
            "pattern（product_id に _）": ({**FB[0], "identity": {**FB[0]["identity"], "product_id": "product_a"}},
                                          ["identity.product_id"]),
            "2つの違反": ({**FB[0], "schema_version": "2.0", "timestamp": "x"}, ["schema_version", "timestamp"]),
        }
        for label, (row, paths) in cases.items():
            with self.subTest(label):
                self._fresh()
                rejected, kept = self._stage([_line(row), _line(FB[1])])
                self.assertEqual([x.split(" ")[1] for x in rejected], [p or "(root)" for p in paths])
                self.assertEqual([r["identity"]["message_id"] for r in kept], ["msg-102"])

    def test_1h_judge_label_must_match_output_format(self) -> None:
        jr = _rows("judge_results.jsonl")[0]
        row = copy.deepcopy(jr)
        row["output_format"] = "five_level"  # ラベルは ternary のまま
        self.assertEqual({v.path for v in self.validator.validate(row)},
                         {f"qc_results.QC-0{i}.label" for i in range(1, 6)})

if __name__ == "__main__":
    unittest.main()
