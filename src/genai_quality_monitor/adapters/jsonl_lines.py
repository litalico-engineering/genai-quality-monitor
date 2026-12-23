"""JSON Lines を1行ずつ読む。

- 行の区切りは改行（\\n）だけにする（JSON Lines の決まり）。str.splitlines() は U+2028・U+2029・NEL でも
  割るので、文字列の中にこれらがあると1行が2つに割れる
- 改行は行の終わりの印なので、最後の改行の後ろは行に数えない。途中の空行は飛ばさず、空の行として返す
- UTF-8 として読めない行は、その行だけを読めないものとして返す。ファイル全体の読み込みは止めない（V6）
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

UNDECODABLE = "UTF-8 として読めません"


@dataclass(frozen=True)
class JsonlLine:
    lineno: int  # 1 から数える
    text: str | None  # 前後の空白を取った行。UTF-8 として読めなければ None
    error: str | None = None  # text が None のときの理由


def iter_jsonl_lines(path: Path) -> Iterator[JsonlLine]:
    lines = path.read_bytes().split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    for lineno, raw in enumerate(lines, start=1):
        try:
            text = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            yield JsonlLine(lineno, None, UNDECODABLE)
            continue
        yield JsonlLine(lineno, text)
