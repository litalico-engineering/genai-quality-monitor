"""JSONL の各行を契約スキーマで検証し、違反を書き出す。

    .venv/bin/python -m genai_quality_monitor.cli.validate_events data/mock_input/core_walkthrough

違反が1件でもあれば終了コード 1 を返す。JSON として読めない行も違反として数える。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterator, TextIO

from ..adapters.contract_validator import ContractValidator, SchemaViolation
from ..adapters.jsonl_lines import iter_jsonl_lines

DEFAULT_SCHEMA_DIR = Path("schemas")


def _jsonl_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.glob("*.jsonl")))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(p)
    return files


def iter_violations(
    validator: ContractValidator, paths: list[Path]
) -> Iterator[tuple[str, SchemaViolation]]:
    """(ファイル名:行番号, 違反) を順に返す。"""
    for file in _jsonl_files(paths):
        for line in iter_jsonl_lines(file):
            source = f"{file}:{line.lineno}"
            if line.text is None:
                yield source, SchemaViolation("", line.error or "")
                continue
            try:
                payload = json.loads(line.text)
            except json.JSONDecodeError as e:
                yield source, SchemaViolation("", f"JSON として読めません: {e.msg}")
                continue
            for v in validator.validate(payload):
                yield source, v


def run(paths: list[Path], schema_dir: Path, out: TextIO) -> int:
    validator = ContractValidator(schema_dir)
    count = 0
    for source, v in iter_violations(validator, paths):
        count += 1
        out.write(f"{source}\t{v.path or '(root)'}\t{v.message}\n")
    out.write(f"違反 {count} 件\n")
    return 1 if count else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, help="JSONL ファイルかディレクトリ")
    parser.add_argument("--schemas", type=Path, default=DEFAULT_SCHEMA_DIR)
    args = parser.parse_args(argv)
    return run(args.paths, args.schemas, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
