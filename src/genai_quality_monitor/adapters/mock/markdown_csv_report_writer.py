"""Managed Grafana の代わりに Markdown と CSV をローカルに書き出すモック。"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Sequence

from ...core.models import Report, ReportTable
from .console_notifier import ALERT_LABELS

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_]+$")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value).replace("|", "\\|").replace("\n", " ")


class MarkdownCsvReportWriter:
    def __init__(self, output_dir: str | Path) -> None:
        self._dir = Path(output_dir)

    def write(self, report: Report) -> Sequence[str]:
        for table in report.tables:
            if not _SAFE_NAME.match(table.name):
                raise ValueError(f"テーブル名は英数字とアンダースコアのみ: {table.name!r}")
        self._dir.mkdir(parents=True, exist_ok=True)
        suffix = report.target_date.isoformat()
        if report.product_id:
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
            lines.append("| " + " | ".join(table.columns) + " |")
            lines.append("| " + " | ".join("---" for _ in table.columns) + " |")
            for row in table.rows:
                lines.append("| " + " | ".join(_cell(row.get(c)) for c in table.columns) + " |")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _write_csv(path: Path, table: ReportTable) -> None:
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(table.columns), extrasaction="ignore")
            writer.writeheader()
            for row in table.rows:
                writer.writerow({c: row.get(c) for c in table.columns})
