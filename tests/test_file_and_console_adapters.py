from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from genai_quality_monitor.adapters.mock import (
    ConsoleNotifier,
    FixtureJudgeClient,
    LocalFileEventSource,
    MarkdownCsvReportWriter,
)
from genai_quality_monitor.core.models import (
    Alert,
    AlertKind,
    JudgeRequest,
    Report,
    ReportTable,
)
from genai_quality_monitor.ports import JudgeUnavailableError

LLM = {
    "schema_version": "1.0",
    "event_type": "llm_invocation",
    "timestamp": "2026-11-10T16:30:00Z",
    "identity": {"product_id": "product-a", "trace_id": "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B", "message_id": "msg-1"},
    "model": {"model_id": "m"},
    "usage": {"input_tokens": 1, "output_tokens": 1},
}
FB = {
    "schema_version": "1.0",
    "event_type": "feedback",
    "timestamp": "2026-11-10T17:00:00Z",
    "identity": {"product_id": "product-a", "message_id": "msg-1"},
    "feedback": {"rating": "thumbs_down"},
}
JUDGE = {
    "schema_version": "0.1",
    "event_type": "judge_result",
    "trace_id": "product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B",
    "product_id": "product-a",
    "message_id": "msg-1",
    "evaluated_at": "2026-11-10T16:31:00Z",
    "output_format": "ternary",
    "judge": {"model_id": "judge-x", "prompt_version": "j1"},
    "qc_results": {"QC-01": {"label": "OK"}, "QC-02": {"label": "critical", "reason": "捏造"}},
}


def _write_lines(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class LocalFileEventSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        _write_lines(self.dir / "a.jsonl", [json.dumps(LLM), "", "{broken", json.dumps([1])])
        # キー順だけ違う同一イベント → 同じハッシュ
        reordered = json.dumps(dict(reversed(list(FB.items()))))
        _write_lines(self.dir / "b.jsonl", [json.dumps(FB), reordered, json.dumps({"x": 1})])
        (self.dir / "ignored.txt").write_text("not read", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_reads_valid_events_and_collects_rejected(self) -> None:
        src = LocalFileEventSource(self.dir)
        events = list(src.read())
        self.assertEqual([e.event_type for e in events], ["llm_invocation", "feedback", "feedback"])
        self.assertEqual(events[0].source, "a.jsonl:1")
        self.assertEqual(events[1].idempotency_key, events[2].idempotency_key)
        self.assertEqual(events[0].idempotency_key,
                         "llm_invocation#product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B#2026-11-10T16:30:00Z")
        # feedback に trace_id がないときは product_id/message_id で代替
        self.assertEqual(events[1].idempotency_key, "feedback#product-a/msg-1#2026-11-10T17:00:00Z")
        self.assertEqual(
            [r.source for r in src.rejected], ["a.jsonl:3", "a.jsonl:4", "b.jsonl:3"]
        )

    def test_filter_by_event_type_and_rejected_reset(self) -> None:
        src = LocalFileEventSource(self.dir / "b.jsonl")
        self.assertEqual(len(list(src.read("feedback"))), 2)
        self.assertEqual(len(src.rejected), 1)
        self.assertEqual(list(src.read("llm_invocation")), [])
        self.assertEqual(len(src.rejected), 1)  # 読み直しで重複して溜まらない

    def test_out_of_range_timestamp_is_rejected_and_reading_continues(self) -> None:
        # UTC にすると 9999 年を超える日時（D-85）。読み込みを止めず rejected() に回す。
        bad = dict(LLM, timestamp="9999-12-31T23:59:59-01:00")
        _write_lines(self.dir / "c.jsonl", [json.dumps(bad), json.dumps(LLM)])
        src = LocalFileEventSource(self.dir / "c.jsonl")
        self.assertEqual([e.source for e in src.read()], ["c.jsonl:2"])
        self.assertEqual(
            [(r.source, r.reason) for r in src.rejected],
            [("c.jsonl:1", "timestamp が不正な日時です（値: '9999-12-31T23:59:59-01:00'）")],
        )

    def test_missing_path_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            list(LocalFileEventSource(self.dir / "nope").read())
        with self.assertRaises(ValueError):
            LocalFileEventSource()


class FixtureJudgeClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "judge.jsonl"
        _write_lines(self.path, [json.dumps(JUDGE)])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _request(self, **kw) -> JudgeRequest:
        base = dict(trace_id=JUDGE["trace_id"], product_id="product-a", input_text="q", output_text="a")
        base.update(kw)
        return JudgeRequest(**base)

    def test_returns_fixture_result(self) -> None:
        client = FixtureJudgeClient.from_jsonl(self.path)
        result = client.evaluate(self._request())
        self.assertEqual(result.output_format, "ternary")
        self.assertEqual(result.qc_results["QC-02"].label, "critical")
        self.assertEqual(result.qc_results["QC-02"].reason, "捏造")
        self.assertEqual(result.judge_model_id, "judge-x")
        self.assertEqual(len(client.requests), 1)

    def test_unknown_trace_or_product_mismatch_raises(self) -> None:
        client = FixtureJudgeClient.from_jsonl(self.path)
        with self.assertRaises(JudgeUnavailableError):
            client.evaluate(self._request(trace_id="unknown"))
        with self.assertRaises(JudgeUnavailableError):
            client.evaluate(self._request(product_id="product-b"))

    def test_invalid_fixture_reports_line(self) -> None:
        bad = dict(JUDGE, output_format="ten_level")
        _write_lines(self.path, [json.dumps(JUDGE), json.dumps(bad)])
        with self.assertRaisesRegex(ValueError, "judge.jsonl:2"):
            FixtureJudgeClient.from_jsonl(self.path)
        _write_lines(self.path, [json.dumps(JUDGE), json.dumps(JUDGE)])
        with self.assertRaisesRegex(ValueError, "重複"):
            FixtureJudgeClient.from_jsonl(self.path)


ALERTS = (
    Alert(AlertKind.BELOW_FLOOR, date(2026, 11, 23), 3.1, 3.2, "product-a"),
    Alert(AlertKind.HARD_GATE_SPIKE, date(2026, 11, 23), 0.05, 0.03, None, "即0点 5/100"),
)


class ConsoleNotifierTest(unittest.TestCase):
    def test_text_output(self) -> None:
        out = io.StringIO()
        ConsoleNotifier(out).notify(ALERTS)
        lines = out.getvalue().splitlines()
        self.assertEqual(
            lines[0], "[ALERT] [product-a] 2026-11-23 ① 最低許容ライン割れ: 値=3.100 閾値=3.200"
        )
        self.assertTrue(lines[1].endswith("④ 突発事故: 値=0.050 閾値=0.030 即0点 5/100"))

    def test_json_output_and_empty(self) -> None:
        out = io.StringIO()
        ConsoleNotifier(out, as_json=True).notify(ALERTS[:1])
        self.assertEqual(json.loads(out.getvalue())["kind"], "below_floor")
        empty = io.StringIO()
        ConsoleNotifier(empty).notify([])
        self.assertEqual(empty.getvalue(), "")


def _write_one_table(directory: str | Path, columns: tuple[str, ...], row: dict, product_id: str | None = "product-a"):
    """1つの表を書き、Markdown の本文と CSV の行（見出しを含む）を返す。"""
    table = ReportTable(name="cells", title="セル", columns=columns, rows=(row,))
    report = Report("r", date(2026, 11, 23), tables=(table,), product_id=product_id)
    paths = MarkdownCsvReportWriter(directory).write(report)
    md = Path(paths[0]).read_text(encoding="utf-8")
    with open(paths[1], encoding="utf-8", newline="") as f:
        csv_rows = list(csv.reader(f))
    return md, csv_rows


class MarkdownCsvReportWriterTest(unittest.TestCase):
    def test_writes_markdown_and_csv(self) -> None:
        table = ReportTable(
            name="qc_scores",
            title="QCごとのスコア",
            columns=("date", "QC-01", "comment"),
            rows=({"date": "2026-11-23", "QC-01": Decimal("3.25"), "comment": "a|b"}, {"date": "2026-11-22"}),
        )
        report = Report(
            title="品質レポート",
            target_date=date(2026, 11, 23),
            summary=("有効件数 100",),
            alerts=ALERTS,
            tables=(table, ReportTable("empty", "空", ("x",), ())),
            product_id="product-a",
        )
        with tempfile.TemporaryDirectory() as d:
            paths = MarkdownCsvReportWriter(Path(d) / "out").write(report)
            names = [Path(p).name for p in paths]
            self.assertEqual(
                names,
                ["report_product-a_2026-11-23.md", "qc_scores_product-a_2026-11-23.csv",
                 "empty_product-a_2026-11-23.csv"],
            )
            md = Path(paths[0]).read_text(encoding="utf-8")
            self.assertIn("| ① 最低許容ライン割れ | 3.10 | 3.20 |  |", md)
            self.assertIn("| 2026-11-23 | 3.25 | a\\|b |", md)
            self.assertIn("データなし", md)
            with open(paths[1], encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["comment"], "a|b")
            self.assertEqual(rows[1]["QC-01"], "")

    def test_no_alerts_and_unsafe_table_name(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            writer = MarkdownCsvReportWriter(d)
            md = Path(writer.write(Report("r", date(2026, 11, 23)))[0]).read_text(encoding="utf-8")
            self.assertIn("## 発火したアラート\n\nなし", md)
            with self.assertRaises(ValueError):
                writer.write(Report("r", date(2026, 11, 23), tables=(ReportTable("../x", "t", ("a",), ()),)))

    def test_rw01_csv_formula_strings_are_quoted(self) -> None:
        values = ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx", "ok"]
        columns = tuple(f"c{i}" for i in range(len(values)))
        with tempfile.TemporaryDirectory() as d:
            _, csv_rows = _write_one_table(d, columns, dict(zip(columns, values)))
        self.assertEqual(csv_rows[1], ["'=1+1", "'+1", "'-1", "'@SUM(A1)", "'\tx", "'\rx", "ok"])

    def test_rw02_negative_numbers_stay_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            _, csv_rows = _write_one_table(
                d, ("a", "b", "c"), {"a": Decimal("-0.30"), "b": -3, "c": "-0.30"}
            )
        self.assertEqual(csv_rows[1], ["-0.30", "-3", "'-0.30"])

    def test_rw03_csv_formula_header_is_quoted(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            _, csv_rows = _write_one_table(d, ("=QC", "b"), {"=QC": Decimal("1.5"), "b": 2})
        self.assertEqual(csv_rows, [["'=QC", "b"], ["1.50", "2"]])

    def test_rw04_markdown_pipes_and_newlines(self) -> None:
        values = ["a|b", "a\r\nb", "a\nb", "a\rb"]
        columns = ("c0", "c1", "c2", "c|3")
        with tempfile.TemporaryDirectory() as d:
            md, _ = _write_one_table(d, columns, dict(zip(columns, values)))
        self.assertIn("| c0 | c1 | c2 | c\\|3 |", md)
        self.assertIn("| a\\|b | a b | a b | a b |", md)
        self.assertNotIn("\r", md)

    def test_rw05_unsafe_product_id_is_rejected_before_writing(self) -> None:
        for product_id in ("../x", "a/b", "a.b", "a b", "", "x\n"):
            with self.subTest(product_id=product_id), tempfile.TemporaryDirectory() as d:
                out = Path(d) / "out"
                with self.assertRaises(ValueError):
                    MarkdownCsvReportWriter(out).write(
                        Report("r", date(2026, 11, 23), tables=(ReportTable("t", "t", ("a",), ()),),
                               product_id=product_id)
                    )
                self.assertEqual(list(Path(d).rglob("*")), [])

    def test_rw06_safe_product_id_is_used_as_is(self) -> None:
        for product_id in ("product-a", "product_c"):
            with self.subTest(product_id=product_id), tempfile.TemporaryDirectory() as d:
                paths = MarkdownCsvReportWriter(d).write(Report("r", date(2026, 11, 23), product_id=product_id))
                self.assertEqual([Path(p).name for p in paths], [f"report_{product_id}_2026-11-23.md"])

    def test_rw07_table_name_is_checked_as_a_whole(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            with self.assertRaises(ValueError):
                MarkdownCsvReportWriter(out).write(
                    Report("r", date(2026, 11, 23), tables=(ReportTable("x\n", "t", ("a",), ()),))
                )
            self.assertEqual(list(Path(d).rglob("*")), [])

    def test_rw08_decimal_two_places_same_in_markdown_and_csv(self) -> None:
        values = [Decimal("3.5"), Decimal("3.50"), Decimal("-0.30"), Decimal("0.00"), Decimal("-0.001")]
        expected = ["3.50", "3.50", "-0.30", "0.00", "0.00"]
        columns = tuple(f"c{i}" for i in range(len(values)))
        with tempfile.TemporaryDirectory() as d:
            md, csv_rows = _write_one_table(d, columns, dict(zip(columns, values)))
        self.assertEqual(csv_rows[1], expected)
        self.assertIn("| " + " | ".join(expected) + " |", md)

    def test_rw09_other_types(self) -> None:
        values = [12, 3.1, True, False, datetime(2026, 11, 23, 1, 0, tzinfo=timezone.utc), date(2026, 11, 23), None]
        expected = ["12", "3.10", "true", "false", "2026-11-23T01:00:00+00:00", "2026-11-23", ""]
        columns = tuple(f"c{i}" for i in range(len(values)))
        with tempfile.TemporaryDirectory() as d:
            md, csv_rows = _write_one_table(d, columns, dict(zip(columns, values)))
        self.assertEqual(csv_rows[1], expected)
        self.assertIn("| " + " | ".join(expected) + " |", md)


if __name__ == "__main__":
    unittest.main()
