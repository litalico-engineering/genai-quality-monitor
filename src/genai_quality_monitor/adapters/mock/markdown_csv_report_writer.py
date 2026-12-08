"""Managed Grafana の代わりに Markdown と CSV をローカルに書き出すモック。"""

from __future__ import annotations

import csv
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from ...core.models import Report, ReportTable
from ...core.rounding import round_decimal_for_compare, round_for_compare
from .console_notifier import ALERT_LABELS

# ファイル名に入れる文字。fullmatch で全体を確かめる（`$` は末尾の改行を通すため: D-79）
_SAFE_NAME = re.compile(r"[A-Za-z0-9_]+")
_SAFE_PRODUCT_ID = re.compile(r"[A-Za-z0-9_-]+")
# 表計算ソフトが式として読む先頭の文字（D-78）
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _format(value: Any) -> str:
    """セルの値を、Markdown と CSV で同じ文字列にする（D-53・D-72・D-80）。"""
    if value is None:
        return ""
    if isinstance(value, bool):  # int より先に見る（bool は int の一種）
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return f"{round_decimal_for_compare(value):.2f}"
    if isinstance(value, float):
        return f"{round_for_compare(value):.2f}"
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _cell(value: Any) -> str:
    """Markdown の表のセル。`|` と改行（CRLF・LF・CR）で表が崩れないようにする（D-78）。"""
    text = _format(value).replace("|", "\\|")
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _csv_cell(value: Any) -> str:
    """CSV のセル。式になりうる文字列の先頭に `'` を付ける。数は数のまま書く（D-78）。"""
    text = _format(value)
    if isinstance(value, (int, float, Decimal)):  # bool も int の一種で、true・false は式にならない
        return text
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


class MarkdownCsvReportWriter:
    def __init__(self, output_dir: str | Path) -> None:
        self._dir = Path(output_dir)

    def write(self, report: Report) -> Sequence[str]:
        # 1つも書く前に確かめる。書き換え・置き換えはしない（別のプロダクトと同じ名前になりうるため: D-79）
        if report.product_id is not None and not _SAFE_PRODUCT_ID.fullmatch(report.product_id):
            raise ValueError(f"product_id は英数字・アンダースコア・ハイフンのみ: {report.product_id!r}")
        for table in report.tables:
            if not _SAFE_NAME.fullmatch(table.name):
                raise ValueError(f"テーブル名は英数字とアンダースコアのみ: {table.name!r}")
        self._dir.mkdir(parents=True, exist_ok=True)
        suffix = report.target_date.isoformat()
        if report.product_id is not None:
            suffix = f"{report.product_id}_{suffix}"

        written: list[Path] = []
        md_path = self._dir / f"report_{suffix}.md"
        md_path.write_text(self._render_markdown(report), encoding="utf-8")
        written.append(md_path)
        for table in report.tables:
            csv_path = self._dir / f"{table.name}_{suffix}.csv"
            self._write_csv(csv_path, table)
            written.append(csv_path)
        return [str(p) for p in written]

    def _render_markdown(self, report: Report) -> str:
        lines = [f"# {report.title}", "", f"- 基準日: {report.target_date.isoformat()}"]
        if report.product_id:
            lines.append(f"- プロダクト: {report.product_id}")
        lines.append("")
        if report.summary:
            lines += ["## サマリー", ""] + [f"- {s}" for s in report.summary] + [""]
        lines += ["## 発火したアラート", ""]
        if report.alerts:
            lines += ["| 種別 | 値 | 閾値 | 補足 |", "| --- | --- | --- | --- |"]
            for a in report.alerts:
                lines.append(
                    f"| {ALERT_LABELS[a.kind]} | {_cell(a.value)} | {_cell(a.threshold)} | {_cell(a.message)} |"
                )
        else:
            lines.append("なし")
        lines.append("")
        for table in report.tables:
            lines += [f"## {table.title}", ""]
            if not table.rows:
                lines += ["データなし", ""]
                continue
            lines.append("| " + " | ".join(_cell(c) for c in table.columns) + " |")
            lines.append("| " + " | ".join("---" for _ in table.columns) + " |")
            for row in table.rows:
                lines.append("| " + " | ".join(_cell(row.get(c)) for c in table.columns) + " |")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _write_csv(path: Path, table: ReportTable) -> None:
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([_csv_cell(c) for c in table.columns])
            for row in table.rows:
                writer.writerow([_csv_cell(row.get(c)) for c in table.columns])
