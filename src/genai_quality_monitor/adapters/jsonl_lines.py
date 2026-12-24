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

# str.strip() の既定では、U+00A0 や U+3000 なども取れて、不正な JSON が正しく見えてしまう
JSON_WHITESPACE = " \t\r\n"


@dataclass(frozen=True)
class JsonlLine:
    lineno: int  # 1 から数える
    text: str | None  # 前後の JSON の空白を取った行。UTF-8 として読めなければ None


def iter_jsonl_lines(path: Path) -> Iterator[JsonlLine]:
    # バイナリで開くと、\n だけで区切られる。テキストで開くと、CR でも割れる
    with path.open("rb") as f:
        for lineno, raw in enumerate(f, start=1):
            try:
                text = raw.decode("utf-8").strip(JSON_WHITESPACE)
            except UnicodeDecodeError:
                yield JsonlLine(lineno, None)
                continue
            yield JsonlLine(lineno, text)
